"""The Project Brain: per-project rules, state and task records in <project>/.brain/.

Rule format inside rules/<domain>.md:

    ### R-<domain>-007 · Short title
    tags: code, python
    why: One line on why the rule exists.
    added: 2026-12-16 · source: user

    Optional longer body text.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .workspace import learned
from .config import MODULE_ROOT, TEMPLATES_DIR, core_rules

BRAIN = ".brain"
RULE_HEADER = re.compile(r"^### (R-[\w-]+-\d+) · (.+)$", re.M)
FILE_CAP_TOKENS = 8000
FILE_CAP_RULES = 150


def tokens(text: str) -> int:
    """Rough token estimate (≈4 characters per token)."""
    return max(1, len(text) // 4)


def today() -> str:
    return dt.date.today().isoformat()


@dataclass
class Rule:
    rid: str
    title: str
    tags: list[str] = field(default_factory=list)
    text: str = ""


def brain_dir(project: Path) -> Path:
    return project / BRAIN


def has_brain(project: Path) -> bool:
    return brain_dir(project).is_dir()


def parse_rules(text: str) -> list[Rule]:
    rules: list[Rule] = []
    matches = list(RULE_HEADER.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[m.start():end].strip()
        tag_line = re.search(r"^tags:\s*(.+)$", block, re.M)
        tags = [t.strip().lower() for t in tag_line.group(1).split(",")] if tag_line else []
        rules.append(Rule(m.group(1), m.group(2).strip(), tags, block))
    return rules


# ── Init ─────────────────────────────────────────────────────────────────────

def available_domains() -> list[str]:
    return sorted(p.stem for p in (TEMPLATES_DIR / "domains").glob("*.md"))


def init(project: Path, domains: list[str]) -> dict:
    """Create .brain/ from templates. Never overwrites existing files."""
    bdir = brain_dir(project)
    created, skipped = [], []
    src_root = TEMPLATES_DIR / "brain"
    for src in src_root.rglob("*"):
        if src.is_dir():
            continue
        dst = bdir / src.relative_to(src_root)
        if dst.exists():
            skipped.append(str(dst.relative_to(project)))
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(src.read_text(encoding="utf-8").replace("{{DATE}}", today()), encoding="utf-8")
        created.append(str(dst.relative_to(project)))
    unknown = []
    for d in domains:
        src = TEMPLATES_DIR / "domains" / f"{d}.md"
        if not src.exists():
            unknown.append(d)
            continue
        dst = bdir / "rules" / f"{d}.md"
        if dst.exists():
            skipped.append(str(dst.relative_to(project)))
            continue
        text, own = src.read_text(encoding="utf-8"), learned("notes") / "Rules" / f"{d}.md"
        if own.exists():  # the user's standing rules for this kind of work
            mine = own.read_text(encoding="utf-8"); first = RULE_HEADER.search(mine)
            text = text.rstrip() + "\n\n" + mine[first.start():] if first else text
        dst.write_text(text.replace("{{DATE}}", today()), encoding="utf-8")
        created.append(str(dst.relative_to(project)))
    (bdir / "tasks").mkdir(parents=True, exist_ok=True)
    _attach_claude_md(project)
    write_index(project)
    return {"created": created, "skipped_existing": skipped, "unknown_domains": unknown,
            "available_domains": available_domains()}


CLAUDE_MD_MARK = "<!-- worker-module -->"
CLAUDE_MD_BLOCK = f"""
{CLAUDE_MD_MARK}
## Project Brain (worker module)
At the start of every session, read `.brain/INDEX.md`, `.brain/rules/global.md` and `.brain/state.md`.
Read other `.brain/` files only when the task needs them.
When the user states a rule ("always…", "never…", "from now on…", "make that a rule"), record it with the
worker module's `rule_add` tool. Delegate routine work with the worker module (see the `worker-module` skill).
"""


def _attach_claude_md(project: Path) -> None:
    path = project / "CLAUDE.md"
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    if CLAUDE_MD_MARK in current:
        return
    path.write_text(current.rstrip() + "\n" + CLAUDE_MD_BLOCK, encoding="utf-8")


# ── Rules ────────────────────────────────────────────────────────────────────

def _domain_file(project: Path, domain: str) -> Path:
    safe = re.sub(r"[^a-z0-9-]", "-", domain.lower()).strip("-") or "global"
    return brain_dir(project) / "rules" / f"{safe}.md"


def add_rule(project: Path, domain: str, title: str, rule: str, why: str,
             tags: list[str], source: str = "user") -> dict:
    path = _domain_file(project, domain)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.exists() else f"# {domain} rules\n"
    domain_key = path.stem
    numbers = [int(r.rid.rsplit("-", 1)[1]) for r in parse_rules(text)]
    rid = f"R-{domain_key}-{(max(numbers) + 1) if numbers else 1:03d}"
    tag_list = sorted({t.strip().lower() for t in (tags or [domain_key]) if t.strip()})
    block = (f"\n### {rid} · {title.strip()}\n"
             f"tags: {', '.join(tag_list)}\n"
             f"why: {why.strip()}\n"
             f"added: {today()} · source: {source}\n")
    if rule.strip() and rule.strip() != title.strip():
        block += f"\n{rule.strip()}\n"
    path.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    write_index(project)
    size = tokens(path.read_text(encoding="utf-8"))
    count = len(numbers) + 1
    warning = None
    if size > FILE_CAP_TOKENS or count > FILE_CAP_RULES:
        warning = (f"{path.name} is over its cap ({size} tokens, {count} rules). "
                   "Split it by topic and merge duplicates.")
    return {"id": rid, "file": str(path.relative_to(project)), "file_tokens": size, "warning": warning}


def select_rules(project: Path, task_tags: list[str]) -> tuple[str, list[str]]:
    """Core rules + global.md + every domain rule whose tags overlap the task's tags."""
    wanted = {t.lower() for t in task_tags} | {"all"}
    parts = [core_rules().strip()]
    used: list[str] = [r.rid for r in parse_rules(core_rules())]
    rules_dir = brain_dir(project) / "rules"
    if rules_dir.is_dir():
        for f in sorted(rules_dir.glob("*.md")):
            text = f.read_text(encoding="utf-8")
            if f.stem == "global":
                parts.append(text.strip())
                used += [r.rid for r in parse_rules(text)]
                continue
            picked = [r for r in parse_rules(text)
                      if wanted & set(r.tags) or f.stem in wanted]
            if picked:
                parts.append(f"# {f.stem} rules\n\n" + "\n\n".join(r.text for r in picked))
                used += [r.rid for r in picked]
    return "\n\n".join(p for p in parts if p), used


def read_optional(project: Path, name: str, max_tokens: int) -> str:
    path = brain_dir(project) / name
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8").strip()
    if tokens(text) > max_tokens:
        text = text[: max_tokens * 4] + "\n…(cut)"
    return text


# ── Index and status ─────────────────────────────────────────────────────────

def write_index(project: Path) -> None:
    bdir = brain_dir(project)
    lines = ["# Brain index", "", "Generated by the worker module. One line per file.", ""]
    for f in sorted(bdir.rglob("*.md")):
        rel = f.relative_to(bdir).as_posix()
        if rel == "INDEX.md" or rel.startswith("tasks/"):
            continue
        text = f.read_text(encoding="utf-8")
        n_rules = len(parse_rules(text))
        first = next((ln.strip("# ").strip() for ln in text.splitlines() if ln.strip()), "")
        extra = f" · {n_rules} rules" if n_rules else ""
        lines.append(f"- `{rel}` · {first}{extra} · ~{tokens(text)} tokens")
    n_tasks = len(list((bdir / "tasks").glob("T-*"))) if (bdir / "tasks").exists() else 0
    lines += ["", f"Delegated tasks on record: {n_tasks} (in `tasks/`)."]
    (bdir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def status(project: Path) -> dict:
    bdir = brain_dir(project)
    if not bdir.is_dir():
        return {"brain": False, "hint": "Run brain_init for this project.",
                "available_domains": available_domains()}
    write_index(project)
    files, warnings = [], []
    for f in sorted((bdir / "rules").glob("*.md")):
        text = f.read_text(encoding="utf-8")
        n, t = len(parse_rules(text)), tokens(text)
        files.append({"file": f"rules/{f.name}", "rules": n, "tokens": t})
        if t > FILE_CAP_TOKENS or n > FILE_CAP_RULES:
            warnings.append(f"rules/{f.name} is over its cap; split it and merge duplicates.")
    state = bdir / "state.md"
    if state.exists() and tokens(state.read_text(encoding="utf-8")) > 2500:
        warnings.append("state.md is long; move finished items into decisions.md.")
    return {"brain": True, "rule_files": files, "warnings": warnings,
            "index": (bdir / "INDEX.md").read_text(encoding="utf-8")}


# ── Tasks ────────────────────────────────────────────────────────────────────

def new_task_dir(project: Path) -> tuple[str, Path]:
    base = brain_dir(project) / "tasks" if has_brain(project) else project / ".worker-tasks"
    base.mkdir(parents=True, exist_ok=True)
    nums = [int(p.name[2:6]) for p in base.glob("T-[0-9][0-9][0-9][0-9]*") if p.name[2:6].isdigit()]
    tid = f"T-{(max(nums) + 1) if nums else 1:04d}"
    d = base / tid
    d.mkdir()
    return tid, d


def find_task_dir(project: Path, task_id: str) -> Path | None:
    for base in (brain_dir(project) / "tasks", project / ".worker-tasks"):
        d = base / task_id
        if d.is_dir():
            return d
    return None


def copy_images(images: list[Path], dest: Path) -> list[str]:
    names = []
    for img in images:
        if img.exists():
            shutil.copy2(img, dest / img.name)
            names.append(img.name)
    return names
