"""Keeps each app plugin checked out from its own branch, current, and installed in its app.

    python -m worker_module.plugins status            what is where
    python -m worker_module.plugins update [app]      fetch, fast-forward and install now
    python -m worker_module.plugins install [app]     install what is checked out (after editing it here)

The connector calls daily() when a Claude session starts: at most one check a day. Git uses the
sign-in this PC already has; nothing is stored here. A plugin folder with unsaved edits is never
overwritten. Installed files are read when the app's panel opens, so an update shows up next time.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import yaml

from .config import MODULE_ROOT

ROOT = Path(MODULE_ROOT)
HOME = ROOT / "plugins"
STATE = ROOT / "logs" / "studio" / "plugins.json"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def registry() -> dict:
    return yaml.safe_load((ROOT / "config" / "plugins.yaml").read_text(encoding="utf-8"))["plugins"]


def _git(*args: str, cwd: Path | None = None, timeout: int = 60) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}  # never hang waiting for a sign-in window
    r = subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True, text=True, encoding="utf-8",
                       timeout=timeout, env=env, creationflags=NOWIN)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout.strip()


def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")


@contextmanager
def _lock():
    """Several Claude sessions can start at once; only one of them updates."""
    f = STATE.with_suffix(".lock")
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists() and time.time() - f.stat().st_mtime > 180:
        f.unlink(missing_ok=True)
    try:
        os.close(os.open(f, os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        raise RuntimeError("another session is updating the plugins right now") from None
    try:
        yield
    finally:
        f.unlink(missing_ok=True)


def checkout(app: str, branch: str) -> Path:
    d = HOME / app
    if not (d / ".git").exists():
        _git("worktree", "prune")
        try:
            _git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        except RuntimeError:
            _git("fetch", "origin", f"{branch}:refs/remotes/origin/{branch}")
            _git("branch", "--track", branch, f"origin/{branch}")
        _git("worktree", "add", str(d), branch)
    return d


def pull(app: str, branch: str) -> str:
    d = checkout(app, branch)
    if _git("status", "--porcelain", cwd=d):
        return "has unsaved edits here, so it was left alone"
    _git("fetch", "origin", f"{branch}:refs/remotes/origin/{branch}", cwd=d)
    before = _git("rev-parse", "HEAD", cwd=d)
    if _git("rev-list", "--count", f"origin/{branch}..HEAD", cwd=d) != "0":
        return "has commits that are not on GitHub yet"
    _git("merge", "--ff-only", f"origin/{branch}", cwd=d)
    return "updated" if _git("rev-parse", "HEAD", cwd=d) != before else "current"


def _targets(p: dict) -> list[Path]:
    """The folders a plugin is installed into; empty when its app is not on this PC."""
    env, home = os.environ, Path(os.environ.get("USERPROFILE", str(Path.home())))
    files, roaming, folder = Path(env.get("ProgramFiles", r"C:\Program Files")), Path(env["APPDATA"]), p["folder"]
    if p["kind"] == "cep":
        adobe = files / "Adobe"
        here = adobe.is_dir() and any(x.name.startswith(p["needs"]) for x in adobe.iterdir())
        return [roaming / "Adobe" / "CEP" / "extensions" / folder] if here else []
    if p["kind"] == "resolve":
        d = Path(env.get("ProgramData", r"C:\ProgramData")) / "Blackmagic Design" / "DaVinci Resolve" / "Support"
        return [d / "Workflow Integration Plugins" / folder] if d.is_dir() else []
    if p["kind"] == "blender":
        apps = [x.name.split()[-1] for x in (files / "Blender Foundation").glob("Blender *")]
        return [roaming / "Blender Foundation" / "Blender" / v / "scripts" / "startup" / folder for v in apps]
    if p["kind"] == "cinema4d":
        apps = [x.name.split()[-1] for x in files.glob("Maxon Cinema 4D 20*")]
        return [d / "plugins" / folder for v in apps for d in (roaming / "Maxon").glob(f"*Cinema 4D {v}_*") if d.is_dir()]
    if p["kind"] == "houdini":
        apps = {".".join(x.name.split()[-1].split(".")[:2]) for x in (files / "Side Effects Software").glob("Houdini [0-9]*")}
        docs = _documents(home)
        return [docs / f"houdini{v}" / folder for v in sorted(apps)]
    raise RuntimeError(f"no installer for {p['kind']} plugins yet")


def _documents(home: Path) -> Path:
    try:  # Documents may have been moved (OneDrive, another drive)
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0]))
    except OSError:
        return home / "Documents"


def _copy(src: Path, dst: Path) -> int:
    if dst.exists() and dst.read_bytes() == src.read_bytes():
        return 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return 1


def install(app: str) -> str:
    """plugin.json: files (its own), core (shared, from plugin_core/), from ({other plugin: files}: one source for both)."""
    d = HOME / app
    p = json.loads((d / "plugin.json").read_text(encoding="utf-8"))
    parts = [(d / f, f) for f in p["files"]] + [(ROOT / "plugin_core" / f, f) for f in p.get("core", [])]
    parts += [(HOME / other / f, f) for other, fs in p.get("from", {}).items() for f in fs]
    targets, n = _targets(p), 0
    if not targets:
        return f"{p['needs']} is not on this PC"
    for dst in targets:
        n += sum(_copy(src, dst / name) for src, name in parts)
        cfg, want = dst / "config.json", json.dumps({"root": str(ROOT)})
        if not cfg.exists() or cfg.read_text(encoding="utf-8") != want:
            cfg.write_text(want, encoding="utf-8")
        if p["kind"] == "resolve":  # Blackmagic's own link module, taken from the Resolve on this PC
            n += _copy(dst.parents[1] / "Developer" / "Workflow Integrations" / "Examples" / "SamplePlugin" / "WorkflowIntegration.node", dst / "WorkflowIntegration.node")
        if p["kind"] == "houdini":
            n += _copy(d / "package.json", dst.parent / "packages" / f"{p['folder']}.json")
    when = p.get("reload", "reopen the panel")
    return f"installed ({n} file{'' if n == 1 else 's'} changed; {when} to load)" if n else "installed, current"


def _ready(app: str | None) -> dict:
    reg = registry()
    if app and app not in reg:
        raise RuntimeError(f"Unknown app {app}. Known: {', '.join(reg)}")
    return {k: v for k, v in reg.items() if v.get("branch") and (k == app if app else v["status"] == "ready")}


def update(app: str | None = None, offline: bool = False) -> dict:
    out = {}
    with _lock():
        state = _state()
        for k, v in _ready(app).items():
            try:
                if offline:
                    checkout(k, v["branch"])
                    got = "from this PC"
                else:
                    got = pull(k, v["branch"])
                out[k] = f"{got}; {install(k)}"
                state[k] = {"branch": v["branch"], "commit": _git("rev-parse", "--short", "HEAD", cwd=HOME / k),
                            "installed": time.strftime("%Y-%m-%d %H:%M")}
            except Exception as e:  # one plugin's trouble must not stop the others
                out[k] = f"failed: {e}"
        if not offline and app is None:
            state["checked"] = time.time()
        _save(state)
    return out


def daily() -> dict:
    return {} if time.time() - _state().get("checked", 0) < 86400 else update()


def status() -> dict:
    state = _state()
    return {k: {**v, **{x: y for x, y in state.get(k, {}).items() if x != "branch"}} for k, v in registry().items()}


if __name__ == "__main__":
    cmd, app = (sys.argv[1:] + ["status", None])[0], (sys.argv[2:] + [None])[0]
    if cmd not in ("status", "update", "install"):
        sys.exit(__doc__)
    for k, v in (status() if cmd == "status" else update(app, offline=cmd == "install")).items():
        print(f"{k:13}", v if isinstance(v, str) else " | ".join(str(x) for x in v.values()))
