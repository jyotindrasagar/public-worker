"""Clean studios, cameras, polished plates, and renders that come out in layers for After Effects and Premiere."""

import math
import os

import bpy
from mathutils import Matrix, Vector

import finish
import kit
from graph import TAU, Graph, absolute, clamp, cos, frac, hexcol, knob, sin


# ---------- shader pieces ----------
def add(g, a, b):
    n = g.raw("ShaderNodeAddShader"); g.put(n.inputs[0], a); g.put(n.inputs[1], b); from_ = type(a); return from_(g, n.outputs[0])


def shadowless(g, s, amount):
    """Lets shadow rays through, so glass brightens a scene instead of dropping black shadows."""
    n = g.raw("ShaderNodeMixShader"); g.put(n.inputs[0], g.node("LightPath")["Is Shadow Ray"] * amount); g.put(n.inputs[1], s); g.put(n.inputs[2], g.node("BsdfTransparent")); return type(s)(g, n.outputs[0])


# ---------- studios ----------
def studio_soft(scene, back=("#f4f4f4", "#d8d8d8"), glint="#202020", sky=("#8c8c8c", "#cfcfcf", "#fbfbfb", "#e8e8e8", "#ffffff"), strength=1.15, turn=0.0, accents=()):
    """What the camera sees is a clean gradient; what the glass sees is a bright studio with a few deep streaks, which draw its edges.
    accents: (colour, direction, size) coloured lights that only show up inside the glass."""
    g = Graph.world(scene); d = g.node("TexCoord")["Generated"]
    if turn is not None:
        d = g.node("VectorRotate", Vector=d, Angle=turn, rotation_type="Z_AXIS")
    x, y, z = g.xyz(d); cam = g.node("LightPath")["Is Camera Ray"]; k = len(sky) - 1; c = g.ramp(z * .5 + .5, *[(i / k, s) for i, s in enumerate(sky)])
    for hue, way, size in accents:
        v = Vector(way).normalized(); near = x * v.x + y * v.y + z * v.z; c = g.mix(g.spread(near, 1 - size * .5, 1.0, 0.0, .9, smooth=True), c, hue)
    streak = g.spread(absolute(frac((x * 1.1 + y * .8 + z * .25) * 1.15 + .2) - .5), .035, .11, 1.0, 0.0, smooth=True); c = g.mix(streak * .9, c, glint); soft = g.spread(z, .45, .75, 0.0, 1.0, smooth=True); win = g.node("TexCoord")["Window"]
    bg = g.ramp(win.y * .7 + win.x * .3, (0.0, back[0]), (1.0, back[1])); g.surface(g.node("Background", Color=g.mix(cam, c, bg), Strength=g.spread(cam, 0.0, 1.0, strength, 1.0) + soft * (1 - cam) * 1.5)); return g


def studio_white(scene, floor=True, grid="#c4c4c4", size=400.0, cell=.5, z=0.0, strength=.7, tone="#e9ecf3"):
    """Bright white product room; the floor may carry a fine coloured grid."""
    g = Graph.world(scene); x, y, zz = g.xyz(g.node("TexCoord")["Generated"]); cam = g.node("LightPath")["Is Camera Ray"]; c = g.ramp(zz * .5 + .5, (0.0, "#cfd6e4"), (.5, "#f3f6fb"), (1.0, "#ffffff")); g.surface(g.node("Background", Color=g.mix(cam, c, "#f1f3f8"), Strength=g.spread(cam, 0.0, 1.0, strength, .92)))
    if not floor:
        return None
    m = Graph.material("White floor"); P = m.position(); fx, fy = absolute(frac(P.x / cell + .5) - .5), absolute(frac(P.y / cell + .5) - .5); line = clamp((fx < .010) + (fy < .010)) if grid else 0.0
    far = m.spread(m.node("CameraData")["View Distance"], 9.0, 34.0, 0.0, 1.0, smooth=True)  # the grid and the floor melt into the room
    m.surface(add(m, m.node("BsdfPrincipled", Base_Color=m.mix(line * .75 * (1 - far), tone, grid or "#ffffff"), Roughness=.38, Specular_IOR_Level=.35), m.node("Emission", Color="#eef1f7", Strength=far * .55 * strength))); me = bpy.data.meshes.new("Floor"); h = size / 2; me.from_pydata([(-h, -h, z), (h, -h, z), (h, h, z), (-h, h, z)], [], [(0, 1, 2, 3)]); me.materials.append(m.m); o = bpy.data.objects.new("Floor", me); scene.collection.objects.link(o); return o


def light(scene, at, energy, size, colour="#ffffff", aim=(0, 0, 0), only=None):
    """A soft panel light. only: a collection, so it touches nothing else (light linking)."""
    l = bpy.data.lights.new("Panel", "AREA"); l.energy, l.size, l.color = energy, size, hexcol(colour)[:3]; o = bpy.data.objects.new("Panel", l); scene.collection.objects.link(o); o.location = at; o.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    if only:
        o.light_linking.receiver_collection = only
    return o


def camera(scene, at, aim=(0, 0, 0), lens=58, focus=None, fstop=2.8, ortho=None):
    c = bpy.data.cameras.new("Camera"); c.lens = lens; o = bpy.data.objects.new("Camera", c); scene.collection.objects.link(o); scene.camera = o; o.location = at; o.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    if ortho:
        c.type, c.ortho_scale = "ORTHO", ortho
    if focus is not None:
        c.dof.use_dof, c.dof.focus_distance, c.dof.aperture_fstop = True, (Vector(focus) - Vector(at)).length, fstop
    return o


# ---------- shapes that come back often ----------
def slab(name, x, y, z, r, bevel=.02, mat=None, col=None, stand=False, segs=5):
    """A rounded plate with polished edges, centred on its middle. stand: upright, thin along y."""
    me = kit.shape(kit.parse(f"p = box {x} {y} {z} r={r}")["parts"][0][2][0], 1, None, centred=True)
    if stand:
        me.transform(Matrix.Rotation(math.pi / 2, 4, "X"))
    for f in me.polygons:
        f.use_smooth = True
    o = bpy.data.objects.new(name, me); (col or bpy.context.scene.collection).objects.link(o); b = o.modifiers.new("Edges", "BEVEL"); b.width, b.segments, b.limit_method, b.angle_limit = bevel, segs, "ANGLE", math.radians(40); b.harden_normals = False; m = o.modifiers.new("Smooth", "NODES"); m.node_group = kit.smooth_group(); knob(m, "Angle", math.radians(42))
    if mat:
        me.materials.append(mat)
    return o


# ---------- rendering ----------
def quality(scene, width=1920, height=1080, samples=128, bounces=32, alpha=False, view="Standard"):
    dev = finish.cycles(scene, samples); r, c = scene.render, scene.cycles; r.resolution_x, r.resolution_y, r.resolution_percentage = width, height, 100; c.use_adaptive_sampling, c.adaptive_threshold = True, .015; c.use_denoising = True; c.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    c.max_bounces = c.transmission_bounces = bounces; c.transparent_max_bounces, c.glossy_bounces, c.diffuse_bounces = 24, 12, 4; c.sample_clamp_indirect = 6; c.sample_clamp_direct = 0; c.blur_glossy = .3; r.film_transparent = alpha; c.film_transparent_glass = alpha; r.use_persistent_data = bpy.app.version != (5, 3, 0)  # 5.3.0 can turn materials black with it; 5.3.1 is fixed
    scene.view_settings.view_transform = view; r.image_settings.file_format = "PNG"; r.image_settings.color_mode = "RGBA" if alpha else "RGB"; r.image_settings.color_depth = "16" if alpha else "8"; return dev


def picture(scene, path):
    os.makedirs(os.path.dirname(path), exist_ok=True); scene.render.filepath = path; bpy.ops.render.render(write_still=True, scene=scene.name); return path


# ---------- layers for After Effects and Premiere ----------
LAYERS = {"full": "the finished picture", "object": "the objects alone, with alpha", "set": "background and floor with the objects' shadows and reflections, objects taken out", "reflection": "light on the surfaces: put over with Add or Screen",
          "refraction": "light through the glass: Add or Screen", "glow": "what shines by itself: blur it and Add", "depth": "white near, black far: for blur and fog"}


def loop(scene, o, frames=96, name="Turn", turns=1):
    """Runs a knob from 0 to 1 once over the frames; the last frame leads back into the first."""
    m = o.modifiers[0]; i = next(s.identifier for s in m.node_group.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "INPUT" and s.name == name); d = getattr(m.properties.inputs, i).driver_add("value").driver; d.expression = f"(frame-1)/{frames}*{turns}"
    scene.frame_start, scene.frame_end = 1, frames; scene.render.fps = 24


def split_layers(scene, folder, name, exr=False, near=None, far=None, blur=True):
    """Sets the scene up so every render writes all LAYERS as numbered pictures into folder/<layer>/. Things in a collection called
    Set (or an object called Floor) count as background. exr: also one file per frame with every raw pass and object masks (Cryptomatte)."""
    st = bpy.data.collections.get("Set") or bpy.data.collections.new("Set")
    if st.name not in scene.collection.children:
        scene.collection.children.link(st)
    f = scene.objects.get("Floor")
    if f and f.name not in st.objects:
        for c in list(f.users_collection):
            c.objects.unlink(f)
        st.objects.link(f)
    rest = bpy.data.collections.new("Things"); scene.collection.children.link(rest)
    for o in [o for o in scene.collection.objects if o.type == "MESH"]:
        scene.collection.objects.unlink(o); rest.objects.link(o)
    a = scene.view_layers[0]; a.name = "Full"; ob = scene.view_layers.new("Object"); has_floor = bool(st.objects); next(c for c in ob.layer_collection.children if c.name == st.name).indirect_only = True
    s2 = scene.view_layers.new("Set")
    for c in s2.layer_collection.children:
        if c.name != st.name:  # with a floor its shadows stay; without one there is nothing to leave behind
            setattr(c, "indirect_only" if has_floor else "exclude", True)
    a.update()
    for v in scene.view_layers:
        v.use_pass_environment = True
    ob.use_pass_z = ob.use_pass_emit = True
    for k in ("glossy", "transmission"):
        for w in ("direct", "indirect", "color"):
            setattr(ob, f"use_pass_{k}_{w}", True)
    for v in scene.view_layers:
        v.cycles.denoising_store_passes = True
    if exr:
        ob.use_pass_cryptomatte_object = ob.use_pass_cryptomatte_material = True
    r = scene.render; r.film_transparent = True; scene.cycles.film_transparent_glass = False;  # the light stays, the backdrop comes out separately
    scene.cycles.use_denoising = False; r.use_motion_blur = blur; r.motion_blur_shutter = .5; r.use_compositing = True
    try:
        r.compositor_device = "GPU"
    except TypeError:
        pass
    t = bpy.data.node_groups.new("Layers", "CompositorNodeTree"); scene.compositing_node_group = t; t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor"); g = Graph(t, ("CompositorNode", "ShaderNode", "")); g.o = g.raw("NodeGroupOutput")

    def src(layer):
        n = g.raw("CompositorNodeRLayers"); n.scene = scene; n.layer = layer; return n
    from graph import Val
    F, O = src("Full"), src("Object"); V = lambda n, k: Val(g, next(s for s in n.outputs if s.name == k))
    clean = lambda n, v: g.node("Denoise", Image=v, Albedo=V(n, "Denoising Albedo"), Normal=V(n, "Denoising Normal"))
    back = lambda n: V(n, next(s.name for s in n.outputs if s.name in ("Environment", "Env"))); over = lambda n: g.node("AlphaOver", Background=back(n), Foreground=g.node("SetAlpha", Image=clean(n, V(n, "Image")), Alpha=V(n, "Alpha"), Type="Replace Alpha"), Factor=1.0)
    full = over(F); g.out(full); got = {"full": full, "object": g.node("SetAlpha", Image=clean(O, V(O, "Image")), Alpha=V(O, "Alpha"), Type="Replace Alpha")}
    for k, w in (("reflection", "Glossy"), ("refraction", "Transmission")):
        got[k] = clean(O, g.mix(1.0, g.mix(1.0, V(O, f"{w} Direct"), V(O, f"{w} Indirect"), "ADD"), V(O, f"{w} Color"), "MULTIPLY"))
    got["glow"] = V(O, next(s.name for s in O.outputs if s.name in ("Emission", "Emit"))); cam = scene.camera; dg = a.depsgraph; pts = [x.matrix_world @ Vector(c) for x in dg.object_instances if x.object.type == "MESH" and x.object.original.name not in st.objects and not (x.object.hide_render and not x.is_instance) for c in x.object.bound_box]; q = cam.matrix_world.inverted(); z = [-(q @ p).z for p in pts] or [1, 10]
    got["depth"] = clamp(g.spread(V(O, "Depth"), near or max(.01, min(z)), far or max(z), 1.0, 0.0))
    got["set"] = over(src("Set"))
    for k, v in got.items():
        n = g.raw("CompositorNodeOutputFile"); n.directory = os.path.join(folder, k); n.file_name = f"{name}_{k}_"; n.format.media_type = "IMAGE"; n.format.file_format = "PNG"; n.format.color_mode = "RGBA" if k == "object" else "RGB"; n.format.color_depth = "16"; n.file_output_items.new("RGBA", ""); g.put(n.inputs[0], v)
    r.image_settings.media_type = "MULTI_LAYER_IMAGE" if exr else "IMAGE"; r.image_settings.file_format = "OPEN_EXR_MULTILAYER" if exr else "JPEG"
    if exr:
        r.image_settings.color_depth = "16"; r.image_settings.exr_codec = "DWAA"
    r.filepath = os.path.join(folder, "masks" if exr else "_preview", f"{name}_"); return list(got)


def movies(folder, name, fps=24, layers=None):
    """Numbered pictures -> one ProRes movie per layer (object keeps its alpha; full colour resolution, or thin glass edges change hue). Needs ffmpeg."""
    import glob
    import subprocess
    out = {}
    for k in layers or LAYERS:
        fs = sorted(glob.glob(os.path.join(folder, k, "*.png")))
        if not fs:
            continue
        lst = os.path.join(folder, k, "list.txt"); open(lst, "w", encoding="utf-8").write("".join(f"file '{os.path.basename(f)}'\nduration {1 / fps:.6f}\n" for f in fs)); mov = os.path.join(folder, f"{name}_{k}.mov")
        alpha, rich = k == "object", k not in ("set", "depth"); r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-r", str(fps), "-f", "concat", "-safe", "0", "-i", lst, "-vf", f"setpts=N/({fps}*TB)", "-r", str(fps), "-c:v", "prores_ks", "-profile:v", "4444" if rich else "3", "-pix_fmt", "yuva444p10le" if alpha else "yuv444p10le" if rich else "yuv422p10le", "-vendor", "apl0", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", mov], capture_output=True, text=True)
        os.remove(lst)
        if r.returncode:
            raise RuntimeError(r.stderr[-300:])
        out[k] = mov
    return out
