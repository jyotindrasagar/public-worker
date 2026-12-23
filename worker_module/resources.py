"""Shared GPU/CPU resource manager for every LOCAL model the module runs.

Rules (config/resources.yaml):
  * One local GPU job at a time across ALL module processes (worker server, transcribe
    server, scripts): a cross-process lock file. Cloud workers (Gemini/agy, the free
    swarm, APIs) never take it: they cost no local memory and run in parallel.
  * Models load on demand and unload when idle. Each process records what it has
    loaded in a shared state file; before a load, if free VRAM is short, idle residents
    are asked to unload (Ollama directly over its API, our own processes via an
    eviction flag they poll).
  * Free VRAM is read from nvidia-smi, so Premiere/Resolve/Blender's own GPU use counts.

Usage:
    with gpu_job("transcribe:cohere", need_mb=3000):
        ...load + run...
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

STATE_DIR = Path.home() / ".worker-module"
LOCK_FILE = STATE_DIR / "gpu.lock"
STATE_FILE = STATE_DIR / "gpu-state.json"
EVICT_FILE = STATE_DIR / "gpu-evict"
_DEFAULTS = {
    "idle_unload_s": 120,          # unload a local model this long after its last use
    "ollama_keep_alive": "2m",     # passed on every Ollama call (Ollama's own default is 5m)
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_exe": r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe",
    "ollama_idle_exit_s": 300,     # close the Ollama server after this long with no model loaded
    "vram_reserve_mb": 1500,       # always leave this much free for the creative apps
    "lease_timeout_s": 1800,       # max wait for the GPU before giving up
    "switch_policy": "evict_idle_on_switch",
}
_local_lock = threading.RLock()


def settings() -> dict:
    cfg = dict(_DEFAULTS)
    try:
        from .config import load_yaml
        cfg.update(load_yaml("resources.yaml").get("local", {}))
    except Exception:
        pass
    return cfg


# ── VRAM ────────────────────────────────────────────────────────────────────

def vram() -> dict:
    """{'total_mb', 'free_mb', 'used_mb'} for GPU 0, or {} if no NVIDIA GPU."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total,memory.free,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        total, free, used = (int(x) for x in out.strip().splitlines()[0].split(","))
        return {"total_mb": total, "free_mb": free, "used_mb": used}
    except Exception:
        return {}


# ── shared state: who has what loaded ───────────────────────────────────────

def _read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                             text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def record_resident(name: str, mb: int, loaded: bool) -> None:
    """Note that this process has (or no longer has) model `name` in VRAM."""
    with _local_lock:
        state = _read_state()
        key = f"{os.getpid()}:{name}"
        if loaded:
            state[key] = {"pid": os.getpid(), "model": name, "mb": mb, "last_used": time.time()}
        else:
            state.pop(key, None)
        # drop entries from processes that died
        state = {k: v for k, v in state.items() if _pid_alive(int(v["pid"]))}
        _write_state(state)


def residents() -> list[dict]:
    """Models module processes hold right now (entries of exited processes are dropped)."""
    state = _read_state()
    alive = {k: v for k, v in state.items() if _pid_alive(int(v["pid"]))}
    if len(alive) != len(state):
        with _local_lock:
            _write_state(alive)
    return list(alive.values())


# ── Ollama ──────────────────────────────────────────────────────────────────

def ollama_loaded() -> list[dict]:
    try:
        with urllib.request.urlopen(settings()["ollama_url"] + "/api/ps", timeout=3) as r:
            return [{"model": m["name"], "mb": int(m.get("size_vram", 0)) // 2**20}
                    for m in json.load(r).get("models", [])]
    except Exception:
        return []


def _ollama_server_pids() -> list[int]:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ollama.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return [int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"ollama.exe"')]


def _ensure_watchdog() -> None:
    """One watchdog per running server: it stops the server after ollama_idle_exit_s idle."""
    pid_file = STATE_DIR / "ollama-watchdog.pid"
    try:
        if _pid_alive(int(pid_file.read_text(encoding="utf-8").strip())):
            return
    except (OSError, ValueError):
        pass
    pids = _ollama_server_pids()
    if not pids:
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else py), str(Path(__file__).with_name("ollama_watchdog.py")),
                      str(pids[0]), settings()["ollama_url"], str(settings()["ollama_idle_exit_s"])],
                     creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True)


def ensure_ollama(timeout_s: float = 30) -> bool:
    """Start Ollama's server (headless, no window, ~50 MB idle) if it isn't running, and make
    sure a watchdog will close it after a few idle minutes. Never the desktop app: that app
    alone holds several GB of RAM."""
    url = settings()["ollama_url"] + "/api/version"
    def up() -> bool:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return True
        except Exception:
            return False
    if not up():
        exe = os.path.expandvars(settings().get("ollama_exe", ""))
        if not exe or not Path(exe).exists():
            return False
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        env = dict(os.environ, **{k: str(v) for k, v in (settings().get("ollama_env") or {}).items()})
        subprocess.Popen([exe, "serve"], creationflags=flags, env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        deadline = time.time() + timeout_s
        while not up():
            if time.time() > deadline:
                return False
            time.sleep(0.5)
    _ensure_watchdog()
    return True


def ensure_app(name: str, exe: str, url: str, idle_exit_s: float = 300, timeout_s: float = 60) -> bool:
    """Make sure a helper app (e.g. FreeLLMAPI) answers at `url`. If it isn't running, open it
    minimised and attach a watchdog that closes it after `idle_exit_s` with no use. An app the
    user opened themselves is used but never closed by the module."""
    last_use = STATE_DIR / f"{name}.last-use"
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    last_use.touch()

    def up() -> bool:
        try:
            urllib.request.urlopen(url, timeout=3).read()
            return True
        except urllib.error.HTTPError:
            return True  # it answered (401/404 still means the app is running)
        except Exception:
            return False
    if up():
        return True
    exe = os.path.expandvars(exe)
    if not Path(exe).exists():
        return False
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 7  # SW_SHOWMINNOACTIVE: minimised, doesn't steal focus
    proc = subprocess.Popen([exe], startupinfo=si, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True)
    deadline = time.time() + timeout_s
    while not up():
        if time.time() > deadline:
            return False
        time.sleep(1)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else py), str(Path(__file__).with_name("app_watchdog.py")),
                      str(proc.pid), str(last_use), str(idle_exit_s)],
                     creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True)
    return True


def touch_app(name: str) -> None:
    try:
        (STATE_DIR / f"{name}.last-use").touch()
    except OSError:
        pass


def ollama_unload(model: str) -> bool:
    body = json.dumps({"model": model, "keep_alive": 0}).encode()
    req = urllib.request.Request(settings()["ollama_url"] + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=15).read()
        return True
    except Exception:
        return False


def ollama_unload_all() -> list[str]:
    return [m["model"] for m in ollama_loaded() if ollama_unload(m["model"])]


# ── eviction: ask other module processes to drop idle models ────────────────

def request_eviction() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    EVICT_FILE.write_text(f"{os.getpid()} {time.time()}", encoding="utf-8")


def eviction_requested(since: float) -> bool:
    try:
        pid, ts = EVICT_FILE.read_text(encoding="utf-8").split()
        return int(pid) != os.getpid() and float(ts) > since
    except Exception:
        return False


def make_room(need_mb: int, keep: str | None = None) -> dict:
    """Switch the GPU to model `keep`: every OTHER idle local model is unloaded now
    (switch_policy: evict_idle_on_switch), not when its idle timer runs out. A model that is
    busy is never touched: callers hold the gpu_job lease, so a busy job finishes first."""
    s = settings()
    report = {"needed_mb": need_mb, "freed": []}
    if s.get("switch_policy", "evict_idle_on_switch") == "evict_idle_on_switch" or (
            vram() and vram()["free_mb"] - s["vram_reserve_mb"] < need_mb):
        for m in ollama_loaded():
            if keep != f"ollama:{m['model']}" and ollama_unload(m["model"]):
                report["freed"].append(f"ollama:{m['model']}")
        others = [r for r in residents() if int(r["pid"]) != os.getpid() and r["model"] != keep]
        if others:
            request_eviction()
            deadline = time.time() + 8  # residents poll every few seconds
            while time.time() < deadline and [r for r in residents()
                                              if int(r["pid"]) != os.getpid() and r["model"] != keep]:
                time.sleep(0.5)
            report["freed"].append("asked other module processes to unload idle models")
    report["free_mb_after"] = vram().get("free_mb")
    return report


# ── the lease: one local GPU job at a time, across processes ────────────────

@contextlib.contextmanager
def _file_lock(timeout_s: float):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(LOCK_FILE, "a+")
    start = time.time()
    try:
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() - start > timeout_s:
                    raise TimeoutError("GPU busy with another local job for too long")
                time.sleep(0.5)
        yield
    finally:
        try:
            if sys.platform == "win32":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()


@contextlib.contextmanager
def gpu_job(name: str, need_mb: int = 0):
    """Hold the machine-wide GPU lease while running a local model job."""
    with _local_lock, _file_lock(settings()["lease_timeout_s"]):
        make_room(need_mb, keep=name)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        (STATE_DIR / "gpu-holder").write_text(f"{os.getpid()} {name} {time.time()}", encoding="utf-8")
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                (STATE_DIR / "gpu-holder").unlink()


def status() -> dict:
    holder = None
    with contextlib.suppress(OSError, ValueError):
        pid, name, ts = (STATE_DIR / "gpu-holder").read_text(encoding="utf-8").split(" ", 2)
        holder = {"pid": int(pid), "job": name, "for_s": round(time.time() - float(ts))}
    return {"vram": vram(), "gpu_job": holder, "module_models": residents(),
            "ollama_models": ollama_loaded(), "settings": settings()}
