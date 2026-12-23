"""3D from a chat: short lines -> an editable Blender model, pictures of it, export for Unreal, and renders of the user's own ready scenes.

Building happens in the open Blender when there is one (the user watches, one undo step), else in a file. Pictures, baking, export
and renders always run in a second Blender without a window, on a copy, so the user's Blender stays free."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import workspace
from .config import MODULE_ROOT, load_yaml

KIT = MODULE_ROOT / "model"
LOGS = MODULE_ROOT / "logs" / "model"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def blender() -> Path:
    found = sorted((Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation").glob("Blender */blender.exe"), key=lambda p: [int(x) for x in p.parent.name.split()[-1].split(".") if x.isdigit()])
    if not found:
        raise ValueError("Blender is not installed on this PC.")
    return found[-1]


def shelf() -> Path:
    """Where the libraries' index and everything fetched from them is kept."""
    return (workspace.root() or LOGS) / "Library"


def live(call) -> bool:
    try:
        call("blender", "hello", timeout=5)
        return True
    except ValueError:
        return False


def _in_blender(call, code: str, why: str):
    head = f"import sys, importlib\nif {str(KIT)!r} not in sys.path: sys.path.insert(0, {str(KIT)!r})\nimport graph, ageing, library, assets, scatter, building, clay, kit, weight\n[importlib.reload(m) for m in (graph, ageing, library, assets, scatter, building, clay, kit, weight)]\nlibrary.HOME={str(shelf())!r}\n"
    return call("blender", "code", {"code": head + code, "why": why})


def headless(do: list, file: str = "", save: str = "", timeout: int = 900) -> dict:
    """Runs kit/finish functions in a Blender without a window."""
    with tempfile.TemporaryDirectory() as d:
        job, answer = Path(d) / "job.json", Path(d) / "answer.json"
        job.write_text(json.dumps({"do": do, "new": not file, "save": save, "library": str(shelf()), "answer": str(answer)}), encoding="utf-8")
        r = subprocess.run([str(blender()), "-b", "--factory-startup", *([file] if file else []), "-P", str(KIT / "run.py"), "--", str(job)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NOWIN)
        if not answer.exists():
            raise ValueError("Blender stopped: " + (r.stdout + r.stderr)[-500:])
        out = json.loads(answer.read_text(encoding="utf-8"))
    if "error" in out:
        raise ValueError(out["error"])
    return out


def _copy(call, file: str) -> tuple[str, bool]:
    """The file to look at: the one named, or a copy of what is open in Blender right now."""
    if file:
        return file, False
    if not live(call):
        raise ValueError("Blender is not open. Give the .blend file, or open Blender.")
    LOGS.mkdir(parents=True, exist_ok=True)
    f = LOGS / f"copy-{int(time.time() * 1000)}.blend"
    call("blender", "code", {"code": f"import bpy\nbpy.ops.wm.save_as_mainfile(filepath={str(f)!r}, copy=True, compress=True)", "why": "a copy to take pictures of"})
    return str(f), True


def build(call, text: str, edit: str, file: str, why: str) -> dict:
    do = f"kit.edit({edit!r}, {text!r})" if edit else f"kit.build({text!r})"
    if not file and live(call):
        r = _in_blender(call, do, why)
        return {**(r.get("value", r) if isinstance(r, dict) and "printed" in r else r), "in": "the open Blender"}
    if not file:
        raise ValueError("Blender is not open: open it to build there, or give file (a .blend to make or change).")
    old = file if Path(file).exists() else ""
    r = headless([["edit", {"name": edit, "lines": text}] if edit else ["build", {"text": text}]], old, str(Path(file).resolve()))
    return {**(r.get("edit") or r["build"]), "file": r["file"]}


def look(call, name: str, views: list[str], wire: bool, zoom: str, file: str, clay: bool = False) -> dict:
    f, mine = _copy(call, file)
    out = LOGS / "looks" / f"{int(time.time() * 1000)}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        return headless([["sheet", {"name": name, "path": str(out), "wire": wire, "clay": clay, "zoom": zoom or None, **({"views": views} if views else {})}]], f)["sheet"]
    finally:
        if mine:
            Path(f).unlink(missing_ok=True)


def export(call, name: str, folder: str, res: int, lods: int, collision: str, file: str) -> dict:
    f, mine = _copy(call, file)
    try:
        return headless([["export", {"name": name, "folder": str(workspace.path(folder, "exports")), "res": res, "lods": lods, "collision": collision}]], f)["export"]
    finally:
        if mine:
            Path(f).unlink(missing_ok=True)


def nodes(query: str) -> list[str]:
    """Node lookup for the installed Blender; the index is made on first use."""
    exe = blender()
    f = LOGS / f"nodes-{exe.parent.name.split()[-1]}.json"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(exe), "-b", "--factory-startup", "-P", str(KIT / "nodes.py"), "--", str(f)], capture_output=True, timeout=120, creationflags=NOWIN)
    d = json.loads(f.read_text(encoding="utf-8"))
    import importlib.util
    s = importlib.util.spec_from_file_location("kit_nodes", KIT / "nodes.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return [json.dumps({query: d["nodes"][query]})] if query in d["nodes"] else m.find(d, query)


def scenes() -> dict:
    """The user's own ready scenes, Learned/3D scenes/*.py (start from templates/scene.py), read without Blender: about, knobs, whether it loops."""
    out = {}
    for f in sorted(workspace.learned("scenes").glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        names = {t.id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name) and t.id in ("SCENES", "LOOPS")}
        for n in tree.body:
            if isinstance(n, ast.FunctionDef) and n.name in names.get("SCENES", {}):
                out[n.name] = {"about": names["SCENES"][n.name], "knobs": [a.arg for a in n.args.args[1:]], "loops": n.name in names.get("LOOPS", ()), "file": str(f)}
    return out


def match(call, name: str, reference: str, points: list, camera: dict, light: str, clay: bool, lens: float, file: str, picture: str = "") -> dict:
    """The model through the camera of a reference picture, next to it; or any picture next to it."""
    out = LOGS / "looks" / f"match-{int(time.time() * 1000)}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not Path(reference).is_file():
        raise ValueError(f"no picture at {reference}")
    if picture:
        return headless([["side_by_side", {"reference": reference, "picture": picture, "path": str(out)}]])["side_by_side"]
    f, mine = _copy(call, file)
    try:
        return headless([["match", {"name": name, "reference": reference, "path": str(out), "points": points or None, "camera": camera or None, "light": light, "clay": clay, "lens": lens or None}]], f)["match"]
    finally:
        if mine:
            Path(f).unlink(missing_ok=True)


# ---------- libraries ----------
def _library():
    """model/library.py, with its home set: the index over all 3D libraries."""
    import importlib.util
    import sys
    if "studio_library_index" not in sys.modules:
        s = importlib.util.spec_from_file_location("studio_library_index", KIT / "library.py")
        m = importlib.util.module_from_spec(s)
        sys.modules["studio_library_index"] = m
        s.loader.exec_module(m)
    m = sys.modules["studio_library_index"]
    m.HOME = str(shelf())
    m.ONLINE = tuple(load_yaml("library.yaml").get("online") or ())
    return m


def own_folders() -> list[str]:
    """Every library folder of this PC: from the settings, and those registered in Blender itself."""
    out = [f for f in load_yaml("library.yaml").get("folders") or [] if Path(f).exists()]
    code = "import bpy; print('SHELVES', *[l.path for l in bpy.context.preferences.filepaths.asset_libraries if l.path], sep='|')"
    r = subprocess.run([str(blender()), "-b", "--python-expr", code], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, creationflags=NOWIN)
    out += [p for line in r.stdout.splitlines() if line.startswith("SHELVES|") for p in line.split("|")[1:] if Path(p).exists()]
    tops: list[str] = []
    for f in sorted({str(Path(p)) for p in out}, key=len):  # a folder inside another one is read with it
        if not any(Path(t) == Path(f) or Path(t) in Path(f).parents for t in tops):
            tops.append(f)
    return tops


def index() -> dict:
    """Reads all libraries of this PC again."""
    lib = _library()
    folders = own_folders()
    _, unread = lib.scan(folders)
    found = headless([["listing", {"files": unread}]])["listing"] if unread else {}
    lib.scan(folders, found)
    return {"folders": folders, "shelves": lib.shelves()}


def search(query: str, kind: str, most: int, source: str, sheet: bool) -> dict:
    lib = _library()
    if not (shelf() / "own libraries.json").exists():
        index()
    if not query:
        return {"shelves": lib.shelves(), "kinds": "texture, material (ready made), sky, model, nodes", "online": "Powered by Poly Haven and ambientCG"}
    found = lib.find(query, kind, most, source)
    out: dict = {"found": [lib.short(r) for r in found], "from": "Powered by Poly Haven, ambientCG and the user's own libraries"}
    if sheet and found:
        d = LOGS / "looks" / f"shelf-{int(time.time() * 1000)}"
        pics = [p for p in lib.pictures(found, str(d)) if p]
        if pics:
            cols = min(4, len(pics))
            args = [a for p in pics for a in ("-i", p)]
            fit = "".join(f"[{i}:v]scale=300:300:force_original_aspect_ratio=decrease,pad=310:310:(ow-iw)/2:(oh-ih)/2:color=0x808080,setsar=1,format=rgb24[p{i}];" for i in range(len(pics)))
            place = "|".join(f"{i % cols * 310}_{i // cols * 310}" for i in range(len(pics)))
            join = f"{fit}{''.join(f'[p{i}]' for i in range(len(pics)))}xstack=inputs={len(pics)}:layout={place}:fill=0x808080" if len(pics) > 1 else fit[:-1].replace("[p0]", "")
            pic = str(d) + ".jpg"
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-filter_complex", join, "-frames:v", "1", pic], capture_output=True, text=True, creationflags=NOWIN)
            if not r.returncode:
                out["picture"] = pic
                out["order"] = "in the picture from left to right, top to bottom: " + ", ".join(f["name"] for f, p in zip(out["found"], lib.pictures.last) if p)
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    return out


def fetch(name: str, res: str, form: str) -> dict:
    return _library().pack(name, res or "2k", form)


def weigh(call, fix: bool, file: str, why: str) -> dict:
    """What makes the scene heavy; fix: only what cannot change the picture."""
    do = "weight.lighten()" if fix else "weight.weigh()"
    if file:
        return headless([["lighten" if fix else "weigh", {}]], file, file if fix else "")["lighten" if fix else "weigh"]
    if not live(call):
        raise ValueError("Blender is not open. Give the .blend file, or open Blender.")
    r = _in_blender(call, do, why)
    return r.get("value", r) if isinstance(r, dict) and "printed" in r else r


def words(name: str) -> dict:
    """A table of names and what they mean from model/shots.py (RIGS, MOVES), read without Blender."""
    tree = ast.parse((KIT / "shots.py").read_text(encoding="utf-8"))
    return next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == name)


def shot(call, name: str, out: str, light: str, move: str, seconds: float, amount: float, stage: dict, width: int, height: int, samples: int, fps: int, hand: float, layers: bool, file: str, look_: str = "real", drawn: dict | None = None) -> dict:
    """A finished picture or movie of a model, rendered in a second Blender; returns at once."""
    for kind, given in (("RIGS", light), ("MOVES", move)):
        if kind == "RIGS" and given not in words(kind) and _library().info(given)["kind"] == "sky":
            continue
        if given not in words(kind):
            raise ValueError(f"no {given}. There is: " + "; ".join(f"{k} ({v})" for k, v in words(kind).items()))
    frames = max(1, round(seconds * fps))
    folder = workspace.path(out, "renders")
    folder.mkdir(parents=True, exist_ok=True)
    f, mine = _copy(call, file)
    tag = "".join(c if c.isalnum() or c in " -_" else "_" for c in f"{name} {light if look_ == 'real' else look_}" + (f" {move}" if frames > 1 else "")).strip()
    model = {"name": name, "move": move, "amount": amount or None, "fps": fps, "hand": hand, "look": look_, "drawn": drawn or {}, "stage": {"light": light, **stage}}
    if look_ != "real" and layers:
        raise ValueError("layers are for the real look; a drawn one comes as one picture")
    return _start({"scene": tag, "model": model, "copy": f if mine else "", "w": width, "h": height, "samples": samples, "frames": frames, "layers": layers, "exr": False}, folder, f if mine or file else "")


def _start(job: dict, folder: Path, blend: str = "") -> dict:
    n = job["scene"]
    (folder / f"{n}.done.json").unlink(missing_ok=True)  # an earlier render's answer
    f = folder / f"{n}.job.json"
    f.write_text(json.dumps({**job, "library": str(shelf()), "folder": str(folder)}), encoding="utf-8")
    with open(folder / f"{n}.log", "w", encoding="utf-8") as log:
        subprocess.Popen([str(blender()), "-b", "--factory-startup", *([blend] if blend else []), "-P", str(KIT / "render.py"), "--", str(f)], stdout=log, stderr=log, creationflags=NOWIN)
    return {"started": n, "folder": str(folder), "next": "ask studio_3d_status with this folder"}


def render(scene: str, out: str, knobs: dict, width: int, height: int, samples: int, frames: int, layers: bool, exr: bool) -> dict:
    """Starts a render of a ready scene and returns at once; ask status(out) how far it is."""
    known = scenes()
    if scene not in known:
        raise ValueError(f"No scene {scene}. Scenes: {', '.join(known) or 'none yet (templates/scene.py)'}")
    if odd := set(knobs) - set(known[scene]["knobs"]):
        raise ValueError(f"{scene} has no knob {', '.join(sorted(odd))}. Knobs: {', '.join(known[scene]['knobs'])}")
    if frames > 1 and not known[scene]["loops"]:
        raise ValueError(f"{scene} has no loop yet: use frames 1. Scenes that loop: {', '.join(n for n, k in known.items() if k['loops'])}")
    folder = workspace.path(out, "renders")
    folder.mkdir(parents=True, exist_ok=True)
    return _start({"scene": scene, "file": known[scene]["file"], "knobs": knobs, "w": width, "h": height, "samples": samples, "frames": frames, "layers": layers, "exr": exr}, folder)


def status(folder: str) -> dict:
    d = Path(folder) if Path(folder).is_absolute() else workspace.path(folder, "renders")
    out = {}
    for j in d.glob("*.job.json"):
        n = j.name[:-9]
        done = d / f"{n}.done.json"
        if done.exists():
            out[n] = json.loads(done.read_text(encoding="utf-8"))
        else:
            job = json.loads(j.read_text(encoding="utf-8"))
            have = len(list((d / f"{n} layers" / "full").glob("*.png"))) if job["layers"] else len(list((d / f"{n} frames").glob("*.png")))
            log = (d / f"{n}.log").read_text(encoding="utf-8", errors="replace")
            bad = "Traceback" in log
            out[n] = {"failed": log[log.rfind("Traceback"):][-600:]} if bad else {"frames_done": have, "of": job["frames"]}
    return out
