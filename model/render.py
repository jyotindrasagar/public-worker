"""Renders one of the user's own scenes (Learned/3D scenes/*.py) from a job file, in a Blender without a window: a still, a loop, or a loop in layers."""
import glob, importlib.util, json, os, subprocess, sys, time
import bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from looks import *
j = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8")); n, d, t = j["scene"], j["folder"], time.time()
spec = importlib.util.spec_from_file_location("own_scenes", j["file"]); own = importlib.util.module_from_spec(spec); spec.loader.exec_module(own)
bpy.ops.wm.read_factory_settings(use_empty=True); s = bpy.context.scene; o = getattr(own, n)(s, **j["knobs"]); quality(s, j["w"], j["h"], j["samples"], bounces=40); out = {}
if j["frames"] > 1 and not hasattr(o, "modifiers"):
    raise ValueError(f"{n} has no loop of its own yet; render it as a still")
if j["frames"] > 1:
    loop(s, o, j["frames"])
if j["layers"]:
    f = os.path.join(d, f"{n} layers"); split_layers(s, f, n, exr=j["exr"]); s.frame_end = max(1, j["frames"])
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, f"{n}.blend"), compress=True)
if j["layers"]:
    bpy.ops.render.render(animation=True); out["layers"] = movies(f, n) if j["frames"] > 1 else {k: glob.glob(os.path.join(f, k, "*.png"))[0] for k in os.listdir(f) if os.path.isdir(os.path.join(f, k)) and glob.glob(os.path.join(f, k, "*.png"))}; full = os.path.join(f, "full", f"{n}_full_%04d.png")
elif j["frames"] > 1:
    f = os.path.join(d, f"{n} frames"); s.render.filepath = os.path.join(f, f"{n}_"); bpy.ops.render.render(animation=True); full = os.path.join(f, f"{n}_%04d.png")
else:
    out["picture"] = picture(s, os.path.join(d, f"{n}.png"))
if j["frames"] > 1:
    p = os.path.join(d, f"{n}.mp4"); subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "24", "-i", full, "-vf", "loop=2:32767:0,format=yuv420p", "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", p]); out["preview"] = p
out["seconds"] = round(time.time() - t, 1); json.dump(out, open(os.path.join(d, f"{n}.done.json"), "w", encoding="utf-8"))
