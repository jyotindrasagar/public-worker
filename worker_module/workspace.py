"""Where work goes: one folder for project files, renders, exports and everything learned, on a drive with room.

The module itself is only software. What the user taught (notes, effects, styles, skill files, 3D scenes) is never inside it: it lives in
<work folder>/Learned, and is saved to a repository of the user's own when that folder is one. config/workspace.yaml says which folder."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .config import MODULE_ROOT, load_yaml

PLACES = {"projects": "Projects", "renders": "Renders", "exports": "Exports", "training": "Training", "sounds": "Sounds", "tests": "Self tests", "library": "Library"}


LEARNED = {"notes": "", "effects": "Effects", "skills": "Skill files", "scenes": "3D scenes"}  # notes: the vault is the folder itself


def root() -> Path | None:
    f = load_yaml("workspace.yaml").get("folder")
    return Path(f) if f and Path(Path(f).anchor).exists() else None  # a drive this PC does not have: as if nothing was set


def learned(kind: str = "notes") -> Path:
    """Everything the user taught. Without a work folder it is <module>/Learned, which git ignores."""
    return (root() or MODULE_ROOT) / "Learned" / LEARNED[kind]


def save(what: str) -> str:
    """Commits and pushes the Learned folder, when it is a git checkout of the user's own. Says what happened."""
    d = learned()

    def git(*a: str, timeout: int = 60):
        return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        if not (d / ".git").exists():
            return "on this PC only (the Learned folder is not a repository)"
        git("add", "-A")
        if git("diff", "--cached", "--quiet").returncode:
            c = git("commit", "-m", what)
            if c.returncode:
                return "NOT saved to git: " + (c.stderr or c.stdout).strip()[-300:]
        p = git("push", "-q", "-u", "origin", "HEAD")
        return "synced" if not p.returncode else "committed, not pushed: " + p.stderr.strip()[-200:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"not synced: {e}"


def path(given: str, kind: str) -> Path:
    """The folder a tool writes to. A plain name goes into the work folder; a full path is kept, except on the Windows drive."""
    home, p = root(), Path(given)
    if not home:
        return p.resolve()
    if not p.is_absolute():
        return home / PLACES[kind] / p
    system = os.environ.get("SystemDrive", "C:").upper()
    if p.drive.upper() == system and home.drive.upper() != system:
        raise ValueError(f"Work does not go on {p.drive} Give only a name (it goes into {home / PLACES[kind]}) or a path on another drive.")
    return p


def room() -> list[str]:
    """What to tell the user about space: empty when every watched drive has enough."""
    out = []
    for d, want in (load_yaml("workspace.yaml").get("keep_free_gb") or {}).items():
        try:
            free = shutil.disk_usage(f"{str(d).rstrip(':')}:/").free / 2**30
        except OSError:
            continue
        if free < want:
            out.append(f"{d}: has {free:.0f} GB free, the user wants at least {want}. Tell them.")
    return out


def tidy(days: int = 14) -> int:
    """Old pictures the tools made only to look at (never the user's files)."""
    n = 0
    for d in (MODULE_ROOT / "logs" / "studio" / "looks", MODULE_ROOT / "logs" / "model" / "looks"):
        for f in d.glob("*.*") if d.is_dir() else ():
            if f.suffix in (".png", ".jpg") and time.time() - f.stat().st_mtime > days * 86400:
                f.unlink(missing_ok=True)
                n += 1
    return n


# What the module uses or makes but should not hold. Programs keep finding it at the old place, which is only a link to the work folder.
AWAY = {"Models/huggingface": Path.home() / ".cache" / "huggingface", "Models/torch": Path.home() / ".cache" / "torch",
        "Models/word timing engine": MODULE_ROOT / "transcribe" / ".venv-align", "Logs": MODULE_ROOT / "logs"}


def link() -> dict:
    """Links each folder of AWAY to the work folder, and the user's skill files to where Claude looks for skills. A folder that already
    holds something is never touched: it is reported."""
    import _winapi
    home, out, want = root(), {}, {}
    if home:
        want = {k: (home / k, old) for k, old in AWAY.items()}
    for d in learned("skills").glob("*/SKILL.md"):
        want["skill " + d.parent.name] = (d.parent, Path.home() / ".claude" / "skills" / d.parent.name)
    for name, (new, old) in want.items():
        if os.path.isjunction(old):
            out[name] = f"linked already: {os.readlink(old).removeprefix(chr(92) * 2 + '?' + chr(92))}"
        elif old.exists() and any(old.iterdir()):
            out[name] = f"still at {old}: copy it to {new}, check the copy, rename the old one, then run this again"
        else:
            if old.exists():
                old.rmdir()  # empty
            new.mkdir(parents=True, exist_ok=True)
            old.parent.mkdir(parents=True, exist_ok=True)
            _winapi.CreateJunction(str(new), str(old))
            out[name] = f"linked to {new}"
    return out


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["link"]:
        print("\n".join(f"{k}: {v}" for k, v in link().items()) or "nothing to link: no work folder and no skill files yet")
    elif cmd == ["learned"]:
        print(learned())
    elif cmd == ["save"]:
        print(save(" ".join(sys.argv[2:]) or "Learned"))
    else:
        sys.exit("python -m worker_module.workspace link | learned | save <what>")
