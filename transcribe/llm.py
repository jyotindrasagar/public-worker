"""One way to call a language model from the transcriber's tools.

  local  : Ollama (Qwen 3.5 9B) on this PC. Takes the machine-wide GPU lease, so it never
           shares the GPU with a speech model; Ollama's server is started on demand.
  gemini : Gemini through the Antigravity CLI (Google AI Pro plan). No local GPU or RAM.
  others : any OpenAI-style worker from config/workers.yaml (groq, nvidia, openrouter...).
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from worker_module import resources  # noqa: E402


def worker(name: str) -> dict:
    w = yaml.safe_load((ROOT / "config" / "workers.yaml").read_text(encoding="utf-8"))["workers"][name]
    return dict(w, name=name)


def chat(name: str, prompt: str, images: list[str | Path] | None = None, json_mode: bool = False,
         complexity: int = 3, num_ctx: int | None = None, think: bool | None = None) -> str:
    w = worker(name)
    if w["type"] == "ollama":
        return _ollama(w, prompt, images, json_mode, num_ctx, think)
    if w["type"] == "agy":
        return _agy(w, prompt, images, complexity)
    if images:
        raise ValueError(f"{name} is not used for images here")
    from worker_module.adapters import run_openai
    r = asyncio.run(run_openai(w, prompt, Path(tempfile.gettempdir()), complexity))
    if not r.ok:
        raise RuntimeError(r.error)
    return r.text


def _ollama(w: dict, prompt: str, images, json_mode: bool, num_ctx: int | None, think: bool | None = None) -> str:
    if not resources.ensure_ollama():
        raise ConnectionError("Ollama server could not be started")
    opts = dict(w.get("options") or {})
    think = opts.pop("think", False) if think is None else think
    opts["temperature"] = 0
    if num_ctx:
        opts["num_ctx"] = num_ctx
    msg = {"role": "user", "content": prompt}
    if images:
        msg["images"] = [base64.b64encode(Path(p).read_bytes()).decode() for p in images]
    body = {"model": w["model"], "stream": False, "think": think, "options": opts,
            "keep_alive": resources.settings()["ollama_keep_alive"], "messages": [msg]}
    if json_mode:
        body["format"] = "json"
    req = urllib.request.Request(w["base_url"].rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with resources.gpu_job(f"ollama:{w['model']}", int(w.get("vram_mb", 0))):
        with urllib.request.urlopen(req, timeout=w.get("timeout_s", 300)) as r:
            return json.load(r)["message"]["content"]


def _agy(w: dict, prompt: str, images, complexity: int) -> str:
    from worker_module.adapters import run_agy
    tdir = Path(tempfile.mkdtemp(prefix="wm-gemini-"))
    try:
        if images:
            names = []
            for p in images:
                shutil.copy2(p, tdir / Path(p).name)
                names.append(Path(p).name)
            prompt += "\n\nImages to look at (files in this folder): " + ", ".join(names)
        r = asyncio.run(run_agy(w, prompt, tdir, complexity))
    finally:
        shutil.rmtree(tdir, ignore_errors=True)
    if not r.ok:
        raise RuntimeError(r.error)
    return r.text


def json_list(text: str, n: int) -> list[str] | None:
    """Pull a JSON array of exactly n strings out of a model reply (or {"items": [...]})."""
    text = text or ""
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            obj = next((v for v in obj.values() if isinstance(v, list)), None)
    except ValueError:
        m = re.search(r"\[.*\]", text, re.S)
        try:
            obj = json.loads(m.group()) if m else None
        except ValueError:
            obj = None
    if isinstance(obj, list) and len(obj) == n and all(isinstance(x, str) for x in obj):
        return obj
    return None
