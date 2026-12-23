"""Routing, context packs, automatic checks and logging."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import subprocess
import time
from pathlib import Path

from . import brain
from .adapters import ADAPTERS, Result
from .config import LOG_DIR, load_routing, load_workers

_status_cache: dict[str, tuple[float, bool, str]] = {}
_semaphores: dict[str, asyncio.Semaphore] = {}
STATUS_TTL = 90


# ── Availability ─────────────────────────────────────────────────────────────

def set_up(cfg: dict) -> tuple[bool, str]:
    """Instant check, no network: is this worker set up on this PC? `enabled: auto` workers
    are only used once their key exists or their app is installed and signed in."""
    import os
    import shutil
    from .config import env, expand
    if cfg.get("enabled", True) != "auto":
        return True, ""
    if cfg.get("key_env") and not env(cfg["key_env"]):
        return False, f"add the API key as user environment variable {cfg['key_env']}"
    if cfg.get("command"):
        exe = expand(cfg["command"])
        if not (Path(exe).exists() or shutil.which(exe)):
            return False, f"install {cfg.get('install_hint') or exe}"
    marks = cfg.get("signed_in_any") or []
    if marks:
        for m in marks:
            kind, _, val = m.partition(":")
            if kind == "env" and env(val):
                return True, ""
            if kind == "file" and Path(os.path.expandvars(os.path.expanduser(val))).exists():
                return True, ""
        return False, cfg.get("sign_in_hint") or "sign in first"
    return True, ""


async def worker_ready(cfg: dict, fresh: bool = False) -> tuple[bool, str]:
    name = cfg["name"]
    hit = _status_cache.get(name)
    if hit and not fresh and time.monotonic() - hit[0] < STATUS_TTL:
        return hit[1], hit[2]
    setup_ok, setup_note = set_up(cfg)
    if cfg.get("enabled", True) is False:
        result = (False, "disabled in workers.yaml")
    elif not setup_ok:
        result = (False, f"not set up: {setup_note}")
    elif cfg.get("type") not in ADAPTERS:
        result = (False, f"unknown adapter type {cfg.get('type')}")
    else:
        result = await ADAPTERS[cfg["type"]][1](cfg)
    _status_cache[name] = (time.monotonic(), *result)
    return result


async def all_status(fresh: bool = True) -> list[dict]:
    workers = load_workers()
    checks = await asyncio.gather(*(worker_ready(w, fresh) for w in workers.values()))
    return [{"worker": n, "title": w.get("title"), "enabled": w.get("enabled", True),
             "set_up": set_up(w)[0],
             "ready": ok, "note": note, "strength": w.get("strength"), "cost": w.get("cost"),
             "vision": w.get("vision", False), "private": w.get("private", False),
             "good_for": w.get("good_for", [])}
            for (n, w), (ok, note) in zip(workers.items(), checks)]


# ── Context pack ─────────────────────────────────────────────────────────────

OUTPUT_FORMATS = {
    "text": "Reply in plain Markdown.",
    "code": "Reply with ONE fenced code block containing the complete result, then the "
            "ASSUMPTIONS (if any) and RULES APPLIED lines after it. No other prose.",
    "json": "Reply with ONE fenced ```json block containing valid JSON only, then the "
            "RULES APPLIED line after it.",
}


def _read_file_spec(project: Path, spec: str) -> tuple[str, str]:
    m = re.match(r"^(.*?):(\d+)-(\d+)$", spec)
    path_s, start, end = (m.group(1), int(m.group(2)), int(m.group(3))) if m else (spec, None, None)
    path = Path(path_s)
    path = path if path.is_absolute() else project / path
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return spec, f"(could not read: {exc.__class__.__name__})"
    if start:
        lines = lines[start - 1:end]
        return spec, "\n".join(f"{i}: {ln}" for i, ln in enumerate(lines, start))
    return spec, "\n".join(lines)


def build_pack(project: Path, kind: str, brief: str, tags: list[str], files: list[str],
               output: str, complexity: int, image_names: list[str],
               previous: str = "", feedback: str = "") -> tuple[str, list[str]]:
    rules_text, rule_ids = brain.select_rules(project, tags + [kind])
    glossary = brain.read_optional(project, "glossary.md", 1500)
    state = brain.read_optional(project, "state.md", 1200) if complexity >= 3 else ""
    parts = [
        "# ROLE\nYou are a worker on a team led by Claude. Claude split a larger job into pieces "
        "and gave you this one. Do this piece well and nothing more. Claude reviews your work.",
        f"# OUTPUT FORMAT\n{OUTPUT_FORMATS.get(output, OUTPUT_FORMATS['text'])}",
        f"# RULES YOU MUST FOLLOW\n{rules_text}",
    ]
    if glossary:
        parts.append(f"# PROJECT GLOSSARY\n{glossary}")
    if state:
        parts.append(f"# PROJECT STATE (for context only)\n{state}")
    parts.append(f"# TASK ({kind}, difficulty {complexity}/5)\n{brief.strip()}")
    if image_names:
        parts.append("# IMAGES\nThese image files are in the current folder; look at them:\n"
                     + "\n".join(f"- {n}" for n in image_names))
    for spec in files:
        name, content = _read_file_spec(project, spec)
        parts.append(f"# FILE: {name}\n```\n{content}\n```")
    if previous:
        parts.append(f"# YOUR PREVIOUS ATTEMPT (rejected)\n{previous}\n\n"
                     f"# FEEDBACK FROM CLAUDE: fix exactly this\n{feedback}")
    parts.append("# FINISH\nEnd your reply with a line:  RULES APPLIED: <rule IDs>")
    return "\n\n".join(parts), rule_ids


# ── Routing ──────────────────────────────────────────────────────────────────

def lead_worker() -> str | None:
    """Which AI is running the module right now (set per host in its MCP config, e.g.
    WORKER_MODULE_LEAD=muse when Muse Code is the lead). Claude is the default lead."""
    import os
    return (os.environ.get("WORKER_MODULE_LEAD") or "claude").strip().lower()


async def candidates(kind: str, complexity: int, pack_tokens: int, vision: bool,
                     private: bool, forced: str | None) -> tuple[list[dict], list[str]]:
    workers = load_workers()
    routing = load_routing()
    reasons: list[str] = []
    if forced and forced != "auto":
        if forced not in workers:
            return [], [f"no worker named {forced}"]
        names = [forced]
    else:
        names = (routing.get("chains") or {}).get(kind) or routing["defaults"]["unknown_kind"]
    picked = []
    lead = lead_worker()
    for n in names:
        w = workers.get(n)
        if not w:
            continue
        why = None
        if n == lead and not forced:
            why = "is the lead running this session (never delegates to itself)"
        elif not w.get("enabled", True):
            why = "disabled"
        elif w.get("strength", 1) < complexity - 1 and not forced:
            why = f"strength {w.get('strength')} too low for difficulty {complexity}"
        elif vision and not w.get("vision"):
            why = "no vision"
        elif private and not w.get("private"):
            why = "not private"
        elif pack_tokens > w.get("budget_tokens", 16000):
            why = f"pack {pack_tokens} tokens > budget {w.get('budget_tokens')}"
        else:
            ok, note = await worker_ready(w)
            if not ok:
                why = f"unavailable: {note}"
        if why:
            reasons.append(f"{n}: {why}")
        else:
            picked.append(w)
    # Don't spend a quota-heavy worker on a tiny job when something else can take it.
    small = [w for w in picked if pack_tokens >= w.get("min_job_tokens", 0)]
    if small and len(small) < len(picked):
        picked = small + [w for w in picked if w not in small]
    return picked, reasons


def _sem(cfg: dict) -> asyncio.Semaphore:
    if cfg["name"] not in _semaphores:
        _semaphores[cfg["name"]] = asyncio.Semaphore(max(1, int(cfg.get("parallel", 1))))
    return _semaphores[cfg["name"]]


# ── Output handling and checks ───────────────────────────────────────────────

FENCE = re.compile(r"```[\w.+-]*\n(.*?)```", re.S)


ASSUMPTIONS_BLOCK = re.compile(r"^\s*ASSUMPTIONS:.*?(?:\n\s*\n|\Z)", re.S | re.I)
RULES_TRAILER = re.compile(r"\n?\s*RULES APPLIED:.*\Z", re.S | re.I)


def split_notes(text: str) -> tuple[str, str]:
    """Separate the worker's ASSUMPTIONS block and RULES APPLIED line from the answer."""
    assumptions = ""
    m = ASSUMPTIONS_BLOCK.match(text)
    if m:
        assumptions = m.group(0).strip()
        text = text[m.end():]
    return RULES_TRAILER.sub("", text).strip(), assumptions


def extract_body(text: str, output: str) -> tuple[str, str | None]:
    """Return (body, format_error)."""
    if output == "text":
        return split_notes(text)[0], None
    blocks = FENCE.findall(text)
    if not blocks:
        return text, "expected a fenced block but found none"
    body = max(blocks, key=len)
    if output == "json":
        try:
            json.loads(body)
        except json.JSONDecodeError as exc:
            return body, f"invalid JSON: {exc}"
    return body, None


def run_checks(project: Path, checks: list[str], output_file: Path) -> list[dict]:
    results = []
    for cmd in checks:
        full = cmd.replace("{output}", f'"{output_file}"')
        try:
            p = subprocess.run(full, shell=True, cwd=str(project), capture_output=True,
                               text=True, timeout=180, encoding="utf-8", errors="replace")
            results.append({"check": cmd, "passed": p.returncode == 0,
                            "output": (p.stdout + p.stderr)[-1500:]})
        except subprocess.TimeoutExpired:
            results.append({"check": cmd, "passed": False, "output": "timed out after 180s"})
    return results


def log(entry: dict) -> None:
    LOG_DIR.mkdir(exist_ok=True)
    entry["time"] = dt.datetime.now().isoformat(timespec="seconds")
    with open(LOG_DIR / "usage.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ── Delegate one task ────────────────────────────────────────────────────────

async def delegate(project: Path, kind: str, brief: str, complexity: int = 2,
                   tags: list[str] | None = None, files: list[str] | None = None,
                   output: str = "text", output_ext: str = "md", checks: list[str] | None = None,
                   worker: str = "auto", vision: bool = False, private: bool = False,
                   images: list[str] | None = None, retry_of: str | None = None,
                   feedback: str = "") -> dict:
    tags, files, checks, images = tags or [], files or [], checks or [], images or []
    routing = load_routing()
    if complexity >= 5 and worker == "auto":
        return {"ok": False, "claude_keeps": True,
                "error": "Difficulty 5 tasks stay with the lead (routing.yaml: claude_keeps)."}
    if kind in (routing.get("lead_only") or []):
        return {"ok": False, "claude_keeps": True,
                "error": f"'{kind}' acts on the user's accounts (post, send, click, buy). Workers never "
                         "do this. The lead does it only after the user approves that exact action "
                         "in chat (AGENTS.md). For reading the web, use kind 'web_research'."}

    previous = ""
    if retry_of:
        prev_dir = brain.find_task_dir(project, retry_of)
        if prev_dir:
            prev_out = next(iter(sorted(prev_dir.glob("output.*"))), None)
            previous = prev_out.read_text(encoding="utf-8") if prev_out else ""

    tid, tdir = brain.new_task_dir(project)
    img_paths = [Path(i) if Path(i).is_absolute() else project / i for i in images]
    image_names = brain.copy_images(img_paths, tdir)
    vision = vision or bool(image_names)
    pack, rule_ids = build_pack(project, kind, brief, tags, files, output, complexity,
                                image_names, previous, feedback)
    pack_tokens = brain.tokens(pack)
    (tdir / "PACK.md").write_text(pack, encoding="utf-8")

    pool, skipped = await candidates(kind, complexity, pack_tokens, vision, private, worker)
    if not pool:
        record = {"ok": False, "task_id": tid, "pack_tokens": pack_tokens,
                  "error": "No worker can take this task.", "skipped": skipped,
                  "hint": "Split the task, lower the context, or do it yourself."}
        log({"task": tid, "project": str(project), "kind": kind, "ok": False, "skipped": skipped})
        return record

    attempts = []
    result: Result | None = None
    chosen = None
    for cfg in pool:
        run = ADAPTERS[cfg["type"]][0]
        async with _sem(cfg):
            res = await run(cfg, pack, tdir, complexity)
        attempts.append({"worker": cfg["name"], "ok": res.ok, "error": res.error[:300],
                         "seconds": round(res.seconds, 1)})
        if res.ok and res.text.strip():
            result, chosen = res, cfg
            break
        _status_cache.pop(cfg["name"], None)

    if not result:
        log({"task": tid, "project": str(project), "kind": kind, "ok": False, "attempts": attempts})
        return {"ok": False, "task_id": tid, "error": "All workers failed.", "attempts": attempts,
                "skipped": skipped}

    body, format_error = extract_body(result.text, output)
    out_file = tdir / f"output.{output_ext.lstrip('.') or 'md'}"
    out_file.write_text(body, encoding="utf-8")
    (tdir / "raw_reply.md").write_text(result.text, encoding="utf-8")
    check_results = run_checks(project, checks, out_file) if not format_error else []
    passed = format_error is None and all(c["passed"] for c in check_results)
    applied = re.findall(r"R-[\w-]+-\d+", result.text.split("RULES APPLIED")[-1]) \
        if "RULES APPLIED" in result.text else []

    (tdir / "task.md").write_text(
        f"# {tid} · {kind}\n\n- worker: {chosen['name']} ({result.model})\n"
        f"- difficulty: {complexity}/5 · tags: {', '.join(tags) or '-'}\n"
        f"- pack: ~{pack_tokens} tokens · retry_of: {retry_of or '-'}\n"
        f"- automatic checks: {'passed' if passed else 'FAILED'}\n- verdict: pending\n\n"
        f"## Brief\n{brief}\n", encoding="utf-8")
    log({"task": tid, "project": str(project), "kind": kind, "complexity": complexity,
         "worker": chosen["name"], "model": result.model, "ok": True, "checks_passed": passed,
         "pack_tokens": pack_tokens, "in": result.input_tokens, "out": result.output_tokens,
         "seconds": round(result.seconds, 1), "retry_of": retry_of})
    return {
        "ok": True, "task_id": tid, "worker": chosen["name"], "model": result.model,
        "checks_passed": passed, "format_error": format_error, "checks": check_results,
        "output": body, "output_file": str(out_file),
        "assumptions": split_notes(result.text)[1],
        "rules_sent": rule_ids, "rules_worker_says_applied": applied,
        "pack_tokens": pack_tokens, "tokens_in": result.input_tokens,
        "tokens_out": result.output_tokens, "seconds": round(result.seconds, 1),
        "attempts": attempts, "skipped": skipped,
    }


async def swarm(project: Path, jobs: list[dict], defaults: dict) -> dict:
    """Run many independent tasks at once. Each job is a dict of delegate() arguments."""
    async def one(job: dict) -> dict:
        args = {**defaults, **job}
        try:
            return await delegate(project, **args)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{exc.__class__.__name__}: {exc}", "job": job}
    t0 = time.monotonic()
    results = await asyncio.gather(*(one(j) for j in jobs))
    return {"jobs": len(jobs), "succeeded": sum(1 for r in results if r.get("ok")),
            "checks_passed": sum(1 for r in results if r.get("checks_passed")),
            "seconds": round(time.monotonic() - t0, 1), "results": results}


def close_task(project: Path, task_id: str, verdict: str, notes: str = "") -> dict:
    tdir = brain.find_task_dir(project, task_id)
    if not tdir:
        return {"ok": False, "error": f"{task_id} not found"}
    tf = tdir / "task.md"
    text = tf.read_text(encoding="utf-8") if tf.exists() else f"# {task_id}\n"
    text = text.replace("- verdict: pending", f"- verdict: {verdict}")
    if notes:
        text += f"\n## Review notes\n{notes}\n"
    tf.write_text(text, encoding="utf-8")
    log({"task": task_id, "project": str(project), "verdict": verdict, "notes": notes[:300]})
    return {"ok": True, "task_id": task_id, "verdict": verdict}


def stats(days: int = 30) -> dict:
    path = LOG_DIR / "usage.jsonl"
    if not path.exists():
        return {"tasks": 0}
    cutoff = dt.datetime.now() - dt.timedelta(days=days)
    runs, verdicts = {}, {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if dt.datetime.fromisoformat(e["time"]) < cutoff:
            continue
        if "verdict" in e:
            verdicts[e["task"]] = e["verdict"]
        elif e.get("worker"):
            runs[e["task"]] = e
    per: dict[str, dict] = {}
    for tid, e in runs.items():
        s = per.setdefault(e["worker"], {"tasks": 0, "checks_passed": 0, "accepted": 0,
                                         "revised": 0, "rejected": 0, "tokens": 0, "seconds": 0.0})
        s["tasks"] += 1
        s["checks_passed"] += bool(e.get("checks_passed"))
        s["tokens"] += e.get("in", 0) + e.get("out", 0)
        s["seconds"] += e.get("seconds", 0)
        v = verdicts.get(tid)
        if v in ("accepted", "revised", "rejected"):
            s[v] += 1
    return {"days": days, "per_worker": per}
