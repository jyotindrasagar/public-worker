"""Renders from a job file, in a Blender without a window: one of the user's own scenes (Learned/3D scenes/*.py), or a kit model in a ready light with a
camera move. A still, a movie, or a movie in layers. The answer lands next to the job as <name>.done.json."""
import glob, importlib.util, json, os, subprocess, sys, time
import bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from looks import *
import assets, library, shots, toon
j = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8")); n, d, t = j["scene"], j["folder"], time.time(); out, things, moving = {}, None, j["frames"] > 1
library.HOME = j.get("library") or library.HOME
if j.get("copy") and os.path.exists(j["copy"]):  # made only for this render, and read by now
    os.remove(j["copy"])
if j.get("model"):  # the .blend with the model is open already
    k = j["model"]; s, things = shots.stage(k["name"], width=j["w"], tall=j["h"], **k["stage"]); quality(s, j["w"], j["h"], j["samples"], bounces=12, view="AgX")
    if moving:
        shots.move(s, k["move"], j["frames"] / k["fps"], k["amount"], k["fps"], hand=k["hand"], things=things); gone = shots.leaves(s, things)
        if gone is not None:
            out["note"] = f"part of it leaves the picture at {gone} s: use a smaller fill or amount"
    if k.get("look", "real") != "real":
        toon.dress(s, things, k["look"], side=k["stage"].get("side", 30) - 45, **k.get("drawn", {}))
    s.frame_start, s.frame_end = 1, j["frames"]; sharp = assets.sharpen(s, [1, max(1, j["frames"] // 2), j["frames"]] if moving else None, j.get("most", "8k"))
    if sharp:
        out["library"] = {**sharp, "from": "Powered by Poly Haven, ambientCG and your own libraries"}
else:
    spec = importlib.util.spec_from_file_location("own_scenes", j["file"]); own = importlib.util.module_from_spec(spec); spec.loader.exec_module(own)
    bpy.ops.wm.read_factory_settings(use_empty=True); s = bpy.context.scene; o = getattr(own, n)(s, **j["knobs"]); quality(s, j["w"], j["h"], j["samples"], bounces=40)
    if moving and not hasattr(o, "modifiers"):
        raise ValueError(f"{n} has no loop of its own yet; render it as a still")
    if moving:
        loop(s, o, j["frames"])
if j["layers"]:
    f = os.path.join(d, f"{n} layers"); split_layers(s, f, n, exr=j["exr"]); s.frame_end = max(1, j["frames"])
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, f"{n}.blend"), compress=True); fps = s.render.fps
if j["layers"]:
    bpy.ops.render.render(animation=True, scene=s.name); out["layers"] = movies(f, n, fps) if moving else {k: glob.glob(os.path.join(f, k, "*.png"))[0] for k in os.listdir(f) if os.path.isdir(os.path.join(f, k)) and glob.glob(os.path.join(f, k, "*.png"))}; full = os.path.join(f, "full", f"{n}_full_%04d.png")
elif moving:
    f = os.path.join(d, f"{n} frames"); s.render.filepath = os.path.join(f, f"{n}_"); bpy.ops.render.render(animation=True, scene=s.name); full = os.path.join(f, f"{n}_%04d.png")
else:
    out["picture"] = picture(s, os.path.join(d, f"{n}.png"))
if moving:
    p = os.path.join(d, f"{n}.mp4"); again = [] if j.get("model") else ["loop=2:32767:0"]; subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", full, "-vf", ",".join(again + ["format=yuv420p"]), "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", p]); out["preview"] = p
if things:
    s.frame_set(1); out["check"] = shots.judge(s, out.get("picture") or full % 1, things)
out["seconds"] = round(time.time() - t, 1); json.dump(out, open(os.path.join(d, f"{n}.done.json"), "w", encoding="utf-8"))
