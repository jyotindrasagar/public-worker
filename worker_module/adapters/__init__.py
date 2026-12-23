"""Adapters: one per kind of AI service. Each exposes  run()  and  check()."""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .. import resources
from ..config import env, expand


@dataclass
class Result:
    ok: bool
    text: str = ""
    error: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    extra: dict = field(default_factory=dict)


WORKER_INSTRUCTION = (
    "Read the file TASK.md in the current folder and complete the task it describes. "
    "Follow every rule in it. Do not create, edit or delete any files. "
    "Put your entire answer in your reply."
)


def _base_url(cfg: dict) -> str:
    url = cfg.get("base_url") or (env(cfg["base_url_env"]) if cfg.get("base_url_env") else "")
    return (url or "").rstrip("/")


def _headers(cfg: dict) -> dict:
    key = env(cfg["key_env"]) if cfg.get("key_env") else None
    h = {"User-Agent": "worker-module/1.0"}  # Groq's Cloudflare rejects default library agents
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


# ── Ollama (native API) ──────────────────────────────────────────────────────

async def run_ollama(cfg: dict, prompt: str, task_dir: Path, complexity: int) -> Result:
    opts = dict(cfg.get("options") or {})
    think = opts.pop("think", False)
    body = {"model": cfg["model"], "stream": False, "think": think, "options": opts,
            "keep_alive": resources.settings()["ollama_keep_alive"],
            "messages": [{"role": "user", "content": prompt}]}
    t0 = time.monotonic()

    def _call() -> dict:
        resources.ensure_ollama()
        # Local GPU job: take the machine-wide lease (frees idle models first if VRAM is short).
        with resources.gpu_job(f"ollama:{cfg['model']}", need_mb=int(cfg.get("vram_mb", 0))):
            with httpx.Client(timeout=cfg.get("timeout_s", 300)) as c:
                r = c.post(f"{_base_url(cfg)}/api/chat", json=body)
                r.raise_for_status()
                return r.json()

    try:
        data = await asyncio.to_thread(_call)
    except Exception as exc:  # noqa: BLE001
        return Result(False, error=f"ollama: {exc}", seconds=time.monotonic() - t0)
    return Result(True, text=data.get("message", {}).get("content", ""), model=cfg["model"],
                  input_tokens=data.get("prompt_eval_count", 0),
                  output_tokens=data.get("eval_count", 0), seconds=time.monotonic() - t0)


async def check_ollama(cfg: dict) -> tuple[bool, str]:
    try:
        async with httpx.AsyncClient(timeout=4) as c:
            r = await c.get(f"{_base_url(cfg)}/api/tags")
            names = [m["name"] for m in r.json().get("models", [])]
    except Exception as exc:  # noqa: BLE001
        # Ollama closes itself when idle and is started on demand by run_ollama, so a stopped
        # server is fine as long as it can be started and the model is on disk.
        import os
        s = resources.settings()
        exe = os.path.expandvars(s.get("ollama_exe", ""))
        models = os.path.expandvars((s.get("ollama_env") or {}).get("OLLAMA_MODELS", "~/.ollama/models"))
        name, _, tag = cfg["model"].partition(":")
        base = Path(os.path.expanduser(models))
        on_disk = any((base / sub / "library" / name / (tag or "latest")).exists()
                      for sub in ("manifests-v2/ollama.com", "manifests/registry.ollama.ai"))
        if Path(exe).exists() and on_disk:
            return True, "ready (Ollama is stopped; it starts on demand)"
        return False, f"Ollama not reachable ({exc.__class__.__name__}) and can't be started, or the model isn't on disk"
    if cfg["model"] not in names:
        return False, f"Model {cfg['model']} not pulled. Available: {', '.join(names) or 'none'}"
    return True, "ready"


# ── OpenAI-compatible APIs ───────────────────────────────────────────────────

def _app_name(cfg: dict) -> str:
    return Path(cfg["launch"]["exe"]).stem.lower()


def _launch(cfg: dict) -> None:
    """Workers backed by a local app (FreeLLMAPI) open it on demand; see resources.ensure_app."""
    la = cfg.get("launch")
    if la and _base_url(cfg):
        resources.ensure_app(_app_name(cfg), la["exe"], f"{_base_url(cfg)}/models",
                             float(la.get("idle_exit_s", 300)))


_picked_models: dict[str, str] = {}


async def _model(cfg: dict) -> str:
    """`model` if set, else the newest model whose id matches the first `model_pick` pattern
    that matches anything (provider model names change often; this keeps up by itself)."""
    if cfg.get("model"):
        return cfg["model"]
    key = cfg.get("name", _base_url(cfg))
    if key in _picked_models:
        return _picked_models[key]
    import re
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(f"{_base_url(cfg)}/models", headers=_headers(cfg))
        r.raise_for_status()
        ids = [m.get("id", "") for m in r.json().get("data", [])]
    for pat in cfg.get("model_pick") or [".*"]:
        hits = sorted((i for i in ids if re.search(pat, i)), reverse=True)
        if hits:
            _picked_models[key] = hits[0]
            return hits[0]
    raise RuntimeError(f"no model matching {cfg.get('model_pick')} among {len(ids)} models")


async def run_openai(cfg: dict, prompt: str, task_dir: Path, complexity: int) -> Result:
    try:
        model = await _model(cfg)
    except Exception as exc:  # noqa: BLE001
        return Result(False, error=f"model lookup failed: {exc.__class__.__name__}: {exc}")
    body = {"model": model,
            "messages": [{"role": "user", "content": prompt}]}
    t0 = time.monotonic()
    await asyncio.to_thread(_launch, cfg)
    try:
        async with httpx.AsyncClient(timeout=cfg.get("timeout_s", 300)) as c:
            r = await c.post(f"{_base_url(cfg)}/chat/completions", json=body, headers=_headers(cfg))
            if r.status_code >= 400:
                return Result(False, error=f"HTTP {r.status_code}: {r.text[:400]}",
                              seconds=time.monotonic() - t0)
            data = r.json()
    except Exception as exc:  # noqa: BLE001
        return Result(False, error=f"{exc.__class__.__name__}: {exc}", seconds=time.monotonic() - t0)
    finally:
        if cfg.get("launch"):
            resources.touch_app(_app_name(cfg))
    usage = data.get("usage") or {}
    return Result(True, text=data["choices"][0]["message"].get("content") or "",
                  model=r.headers.get("X-Routed-Via") or data.get("model", ""),
                  input_tokens=usage.get("prompt_tokens", 0),
                  output_tokens=usage.get("completion_tokens", 0), seconds=time.monotonic() - t0)


async def check_openai(cfg: dict) -> tuple[bool, str]:
    base = _base_url(cfg)
    if not base:
        return False, f"No address set (env {cfg.get('base_url_env')})."
    await asyncio.to_thread(_launch, cfg)
    if cfg.get("key_env") and not env(cfg["key_env"]):
        return False, f"API key missing: set the user environment variable {cfg['key_env']}."
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{base}/models", headers=_headers(cfg))
        if r.status_code >= 400:
            return False, f"HTTP {r.status_code} from {base}/models"
    except Exception as exc:  # noqa: BLE001
        return False, f"Not reachable ({exc.__class__.__name__}). Is the service running?"
    return True, "ready"


# ── Antigravity CLI (Gemini, AI Pro plan) ────────────────────────────────────

async def _exec(args: list[str], cwd: Path, timeout: float,
                drop_env: list[str] | None = None) -> tuple[int, str, str]:
    """drop_env: prefixes of environment variables the child must NOT inherit (e.g. the lead's
    own ANTHROPIC_* session settings, so a `claude` worker uses its own login)."""
    import os
    env = None
    if drop_env:
        env = {k: v for k, v in os.environ.items() if not any(k.startswith(p) for p in drop_env)}
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd), env=env, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return -1, "", f"timed out after {timeout:.0f}s"
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


async def run_agy(cfg: dict, prompt: str, task_dir: Path, complexity: int) -> Result:
    (task_dir / "TASK.md").write_text(prompt, encoding="utf-8")
    model = (cfg.get("models_by_complexity") or {}).get(complexity, cfg.get("model"))
    timeout = cfg.get("timeout_s", 900)
    args = [expand(cfg["command"]), "-p", WORKER_INSTRUCTION, "--output-format", "json",
            "--print-timeout", f"{timeout}s"]
    if model:
        args += ["--model", model]
    t0 = time.monotonic()
    code, out, err = await _exec(args, task_dir, timeout + 30)
    secs = time.monotonic() - t0
    try:
        data = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
    except json.JSONDecodeError:
        data = {}
    if code != 0 or data.get("status") not in (None, "SUCCESS") or not data.get("response"):
        return Result(False, error=f"agy exit {code}: {(err or out)[-600:]}", seconds=secs)
    usage = data.get("usage") or {}
    return Result(True, text=data["response"], model=model or "",
                  input_tokens=usage.get("input_tokens", 0),
                  output_tokens=usage.get("output_tokens", 0) + usage.get("thinking_tokens", 0),
                  seconds=secs, extra={"conversation_id": data.get("conversation_id")})


async def check_agy(cfg: dict) -> tuple[bool, str]:
    exe = expand(cfg["command"])
    if not Path(exe).exists():
        return False, f"Antigravity CLI not found at {exe}"
    code, out, err = await _exec([exe, "usage"], Path.home(), 30)
    if code != 0:
        return False, f"`agy usage` failed: {(err or out)[-300:]}. Sign in again with `agy`."
    lowest = 100
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[2].rstrip("%").isdigit():
            lowest = min(lowest, int(parts[2].rstrip("%")))
    if lowest <= 2:
        return False, "Quota used up for now:\n" + out.strip()
    return True, "ready · quota: " + " | ".join(
        f"{p[1]} {p[2]}" for p in (l.split("\t") for l in out.splitlines()) if len(p) >= 3)


# ── Muse Code (Meta), subscription via `muse login` ──────────────────────────

def _muse_effort(cfg: dict, complexity: int) -> str:
    return (cfg.get("effort_by_complexity") or {}).get(complexity, "medium")


async def run_muse(cfg: dict, prompt: str, task_dir: Path, complexity: int) -> Result:
    """Headless `muse exec` in the task folder: sandbox on, approvals off (nobody to answer),
    web search and fetch on, so it can research. The task is the prompt file."""
    (task_dir / "TASK.md").write_text(prompt + "\n\n" + WORKER_INSTRUCTION.replace(
        "Read the file TASK.md in the current folder and complete the task it describes. ", ""),
        encoding="utf-8")
    model = cfg.get("model", "muse-spark-1.3")
    args = [expand(cfg["command"]), "exec", "--prompt-file", "TASK.md", "--model", model,
            "--reasoning-effort", _muse_effort(cfg, complexity), "--disable-approval",
            "--workspace", str(task_dir), "--max-model-steps", str(cfg.get("max_steps", 60))]
    t0 = time.monotonic()
    code, out, err = await _exec(args, task_dir, cfg.get("timeout_s", 900))
    secs = time.monotonic() - t0
    if code != 0 or not out.strip():
        return Result(False, error=f"muse exit {code}: {(err or out)[-600:]}", seconds=secs)
    return Result(True, text=out.strip(), model=model, seconds=secs)


async def check_muse(cfg: dict) -> tuple[bool, str]:
    exe = expand(cfg["command"])
    if not (Path(exe).exists() or shutil.which(exe)):
        return False, f"Muse Code not installed ({exe})"
    code, out, err = await _exec([exe, "usage"], Path.home(), 45)
    text = (out or err).strip()
    if code != 0:
        return False, f"`muse usage` failed: {text[-300:]}. Sign in with `muse login`."
    return True, "ready · " + " | ".join(l.strip() for l in text.splitlines() if l.strip())[:300]


# ── Generic command-line agents (Cursor, Codex, …) ───────────────────────────

async def run_cli(cfg: dict, prompt: str, task_dir: Path, complexity: int) -> Result:
    (task_dir / "TASK.md").write_text(prompt, encoding="utf-8")
    exe = expand(cfg["command"])
    exe = shutil.which(exe) or exe  # finds npm .cmd shims (codex.cmd) that Windows won't start by bare name
    args = [exe] + [a.replace("{prompt_file_instruction}", WORKER_INSTRUCTION).replace("{task_dir}", str(task_dir))
                                       for a in cfg.get("args", [])]
    t0 = time.monotonic()
    code, out, err = await _exec(args, task_dir, cfg.get("timeout_s", 900), cfg.get("drop_env"))
    if code != 0 or not out.strip():
        return Result(False, error=f"exit {code}: {(err or out)[-600:]}", seconds=time.monotonic() - t0)
    return Result(True, text=out, model=cfg.get("model", cfg["command"]), seconds=time.monotonic() - t0)


async def check_cli(cfg: dict) -> tuple[bool, str]:
    exe = expand(cfg["command"])
    return (True, "ready") if (Path(exe).exists() or shutil.which(exe)) else (False, f"{exe} not installed")


ADAPTERS = {
    "ollama": (run_ollama, check_ollama),
    "openai": (run_openai, check_openai),
    "agy": (run_agy, check_agy),
    "cli": (run_cli, check_cli),
    "muse": (run_muse, check_muse),
}
