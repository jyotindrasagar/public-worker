"""Runs in a Blender without a window: blender -b [file] -P run.py -- job.json. The answer is written next to the job."""
import json, os, sys, traceback
import bpy
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here); job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8")); out = {}
try:
    import assets, finish, kit, library, match, weight
    library.HOME = job.get("library") or library.HOME
    if job.get("new"):
        bpy.ops.wm.read_factory_settings(use_empty=True)
    for name, args in job["do"]:
        out[name] = getattr(next(m for m in (kit, finish, match, assets, weight) if hasattr(m, name)), name)(**args)
    if job.get("save"):
        os.makedirs(os.path.dirname(job["save"]), exist_ok=True); bpy.ops.wm.save_as_mainfile(filepath=job["save"], compress=True); out["file"] = job["save"]
except Exception as e:
    out = {"error": str(e) if isinstance(e, ValueError) else traceback.format_exc()[-900:]}
json.dump(out, open(job["answer"], "w", encoding="utf-8"), ensure_ascii=False)
