"""Colour for the open timeline: reads the shots, lets color/grade.py work out one correction each, applies them on request."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

from .config import MODULE_ROOT

PY = MODULE_ROOT / "audio" / ".venv" / "Scripts" / "python.exe"  # numpy and scipy live there
APPS = ("premiere", "davinci")


def _engine(*args: str, timeout: int = 600) -> dict:
    if not PY.exists():
        raise ValueError("The colour engine needs the audio part installed: run audio/install.ps1 once.")
    r = subprocess.run([str(PY), str(MODULE_ROOT / "color" / "grade.py"), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise ValueError((r.stderr or r.stdout).strip()[-500:])
    return json.loads(r.stdout)


def _folder(call, app: str) -> Path:
    if app not in APPS:
        raise ValueError("Colour works on timelines: premiere or davinci. In other apps use studio_code.")
    d = call(app, "hello").get("dir")
    if not d:
        raise ValueError("Save the project first, so the plan can be kept with it.")
    return Path(d) / "color"


def _read(f: Path, default):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def plan(call, app: str, opts: dict) -> dict:
    home = _folder(call, app)
    ours = _read(home / "applied.json", {})
    t = call(app, "timeline", {k: v for k, v in (("from", opts.get("start")), ("to", opts.get("end")), ("full", True)) if v is not None})
    shots, left = [], []
    for c in t["clips"]:
        if not c["track"].startswith("V") or c.get("off"):
            continue
        why = None
        if not c.get("media"):
            why = "title, nested or generated"
        elif c["id"] in (opts.get("skip") or []):
            why = "skipped as asked"
        elif not opts.get("regrade") and c["id"] not in ours and (c.get("graded") or any("Lumetri" in x for x in c.get("fx") or [])):
            why = "already graded by hand (regrade=true to include it)"
        if why:
            left.append({"clip": c["id"], "name": c["name"], "start": round(c["start"], 2), "why": why})
            continue
        long = c["end"] - c["start"]
        shots.append({"id": c["id"], "name": c["name"], "media": c["media"], "from": c["srcIn"], "to": c["srcIn"] + long * abs(c.get("speed") or 1), "start": c["start"], "end": c["end"], "track": c["track"]})
    if not shots:
        raise ValueError("No shots to grade there. " + json.dumps(left[:6]))
    out = home / time.strftime("%Y-%m-%d %H%M%S")
    job = {"shots": shots, "out": str(out), **{k: opts[k] for k in ("reference", "target", "look", "strength", "ignore") if opts.get(k) is not None}}
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "job.json"
        f.write_text(json.dumps(job), encoding="utf-8")
        r = _engine("plan", str(f))
    (home / "latest.txt").write_text(out.name, encoding="utf-8")
    for x in r.get("failed", []):
        left.append({"clip": x["id"], "why": x["error"]})
    short = lambda v: "black {black:g} mid {middle:g} white {white:g} cast {cast_a:g}/{cast_b:g} colour {colourfulness:g}".format(**v)
    return {"plan": out.name, "neighbour_jump": r["neighbour_jump"], "still_apart": r["still_apart"], "sheets": r["sheets"],
            "shots": [f"{i} {s['start']:g}s {s['track']} {s['name'][:28]}: {short(s['before'])} -> {short(s['after'])}" + (f" ! {s['before']['warning']}" if s["before"].get("warning") else "") for i, s in enumerate(r["shots"], 1)],
            **({"look": r["look"], "look_as_cdl_off_by": r["look_cdl_off_by"]} if r.get("look") else {}), **({"left_alone": left} if left else {}),
            "next": "Open the sheet with Read and judge it by eye. Nothing has changed on the timeline yet: studio_color_apply does that."}


def apply(call, app: str, name: str, only: list[int], skip: list[int], undo: bool, why: str) -> dict:
    home = _folder(call, app)
    d = home / (name or _read_text(home / "latest.txt"))
    r = _read(d / "plan.json", None)
    if not r:
        raise ValueError(f"No colour plan {name or ''} in {home}. Make one with studio_color_plan.")
    pick = [s for i, s in enumerate(r["shots"], 1) if (not only or i in only) and i not in (skip or [])]
    zero = {"slope": [1, 1, 1], "offset": [0, 0, 0], "power": [1, 1, 1], "saturation": 1}
    clips = [{"clip": s["id"], **(zero if undo else s["fix"])} for s in pick]
    a = {"clips": clips, "why": why}
    if r.get("look") and not undo and app == "davinci":
        a["lut"] = r["look"]
    got = call(app, "grades", a)
    if r.get("look") and app == "premiere":
        call(app, "grades", {"clips": [{"clip": s["id"], **(zero if undo else r["look_cdl"])} for s in pick], "layer": "look", "why": why})
    f = home / "applied.json"
    done = _read(f, {})
    for s in pick:
        if undo:
            done.pop(s["id"], None)
        else:
            done[s["id"]] = d.name
    f.write_text(json.dumps(done), encoding="utf-8")
    return {"clips": len(got["after"]), "plan": d.name, "undone" if undo else "applied": True,
            "next": "Check a few cuts with studio_do look." + (" DaVinci keeps a look LUT on the node after undo: remove it there." if undo and r.get("look") and app == "davinci" else "")}


def _read_text(f: Path) -> str:
    try:
        return f.read_text(encoding="utf-8").strip()
    except OSError:
        raise ValueError("There is no colour plan for this project yet. Make one with studio_color_plan.") from None
