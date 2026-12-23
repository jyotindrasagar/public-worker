"""Ready lights and camera moves for any scene, sized to what is being shown, and a check of the finished picture by numbers.

    things = [o for o in scene.objects if o.type == "MESH"]
    rig(scene, things, "product")                             lights placed and as strong as the size of the things asks for
    cam = frame(scene, things, side=35, height=15, fill=.75)  the camera so that they fill three quarters of the picture
    move(scene, "orbit", seconds=6, amount=40)                keys on a pivot, easy to change by hand
    judge(scene, "picture.png", things)                       what a lighting artist would say about it, measured
"""

import math
import os

import bpy
import numpy as np
from mathutils import Matrix, Vector

import looks

RIGS = {"product": "big soft light above, long strips at both sides, bright rims: clean product pictures", "three": "key, fill and rim: people and single objects", "window": "one big window from the side, dim room: calm and natural",
        "sun": "sun and sky, outside", "golden": "low warm sun and blue shadows, last hour of the day", "dusk": "after sunset: only blue sky", "night": "cool moon from behind, one warm lamp", "dark": "two rims on black: only the outline and the shine", "overcast": "soft even sky, hardly any shadow"}
MOVES = {"hold": "the camera stands still", "turntable": "it turns once on the spot, light and camera stand still; the last frame leads into the first", "orbit": "an arc around the subject, amount in degrees", "push": "slowly closer, amount as part of the distance (.3 = 30 % closer)", "pull": "slowly back",
         "crane": "up while looking at it, amount as part of the distance", "slide": "sideways past it, amount as part of the distance", "zoom": "the lens goes in, the camera stays, amount .3 = 30 % closer", "dolly_zoom": "back while zooming in: the subject keeps its size, the background swells"}


# ---------- what is being shown ----------
def points(things, most=30000):
    """Points of the finished shapes in the world, thinned out when there are very many."""
    dg = bpy.context.evaluated_depsgraph_get(); out = []; light = {o for o in things if o.instance_collection or o.get("kit copies")}
    if light:
        import assets
        at = {}
        for i in dg.object_instances:
            if i.is_instance and i.parent and i.parent.original in light and i.object.type == "MESH":
                at.setdefault(i.parent.original, []).append((i.object, np.array(i.matrix_world)))
        for o, found in at.items():
            for q, m in found[::max(1, len(found) // 2000)]:
                a = np.array([tuple(c) for c in q.bound_box]); out.append(a @ m[:3, :3].T + m[:3, 3])
        for o in light - set(at):
            if o.instance_collection:  # not in this scene yet
                lo, hi = assets.box(o.instance_collection); m = np.array(o.matrix_world); a = np.array([(x, y, z) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]); out.append(a @ m[:3, :3].T + m[:3, 3])
    for o in [o for o in things if o not in light]:
        e = o.evaluated_get(dg); me = e.to_mesh() if o.type in ("MESH", "CURVE", "FONT") else None
        if me and len(me.vertices):
            a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a); a = a.reshape(-1, 3)
        else:
            a = np.array([tuple(c) for c in o.bound_box])
        if me:
            e.to_mesh_clear()
        m = np.array(o.matrix_world); a = a @ m[:3, :3].T + m[:3, 3]; k = max(1, len(a) * len(things) // most); out += [a[::k], a[a.argmin(0)], a[a.argmax(0)]]
    if not out:
        raise ValueError("nothing to show")
    return np.concatenate(out)


def bounds(things):
    a = points(things); return Vector(a.min(0)), Vector(a.max(0))


def around(side, height):
    """Direction from the subject: side 0 is the front (-y), 90 the right; height in degrees above level."""
    a, h = math.radians(side), math.radians(height); return Vector((math.sin(a) * math.cos(h), -math.cos(a) * math.cos(h), math.sin(h)))


# ---------- camera ----------
def frame(scene, things, side=30, height=12, fill=.75, lens=60, across=0.0, up=0.0, fstop=None):
    """A camera from that side with the things filling that part of the picture. across, up: where they stand, -1 to 1 (.33 is on a third).
    lens: 24-35 rooms and drama, 50 as we see, 80 and more for boxy products. fstop: 2.8 blurs the background."""
    A = points(things); lo, hi = Vector(A.min(0)), Vector(A.max(0)); c = (lo + hi) / 2; d = around(side, height); q = (-d).to_track_quat("-Z", "Y"); P = (A - np.array(c)) @ np.array(q.to_matrix()); r = scene.render; w, h = r.resolution_x, r.resolution_y; t = 18 / lens; tx, ty = (t, t * h / w) if w >= h else (t * w / h, t)
    far = float(np.maximum(np.abs(P[:, 0]) / (tx * fill), np.abs(P[:, 1]) / (ty * fill)).__add__(P[:, 2]).max()); cam = looks.camera(scene, c + d * far, c, lens=lens); size = (hi - lo).length; cam.data.clip_start, cam.data.clip_end = max(1e-4, far * .01), (far + size) * 1500
    aim = bpy.data.objects.new("Aim", None); aim.location = c; aim.empty_display_size = size * .05; scene.collection.objects.link(aim); pivot = bpy.data.objects.new("Pivot", None); pivot.location = c; pivot.empty_display_size = size * .1; scene.collection.objects.link(pivot)
    bpy.context.view_layer.update(); cam.parent = pivot; cam.matrix_parent_inverse = pivot.matrix_world.inverted(); aim.parent = None; k = cam.constraints.new("TRACK_TO"); k.target, k.track_axis, k.up_axis = aim, "TRACK_NEGATIVE_Z", "UP_Y"; cam.data.shift_x, cam.data.shift_y = -across * .5 * min(1, w / h), -up * .5 * min(1, h / w)
    if fstop:
        cam.data.dof.use_dof, cam.data.dof.focus_object, cam.data.dof.aperture_fstop = True, aim, fstop
    return cam


def curves(d):
    """The animation curves of an object or its data, whatever way this Blender keeps them."""
    a = d.animation_data
    if not a or not a.action:
        return []
    if hasattr(a.action, "fcurves"):
        return list(a.action.fcurves)
    from bpy_extras.anim_utils import action_get_channelbag_for_slot
    b = action_get_channelbag_for_slot(a.action, a.action_slot); return list(b.fcurves) if b else []


def key(d, path, pairs, ease=True, index=-1):
    for f, v in pairs:
        if index < 0:
            setattr(d, path, v)
        else:
            getattr(d, path)[index] = v
        d.keyframe_insert(path, frame=f, index=index)
    for c in curves(d):
        if c.data_path == path:
            for p in c.keyframe_points:
                p.interpolation = "SINE" if ease else "LINEAR"; p.easing = "EASE_IN_OUT"


def move(scene, kind, seconds=6.0, amount=None, fps=24, ease=True, hand=0.0, cam=None, things=None):
    """Two keys and the rest is Blender's: change them by hand as you like. things: what turns on a turntable (without it the camera goes around). hand: how much a hand holds the camera (.3 calm, 1 nervous)."""
    if kind not in MOVES:
        raise ValueError(f"no move {kind}. Moves: {', '.join(MOVES)}")
    cam = cam or scene.camera; pivot = cam.parent; aim = cam.constraints[0].target if cam.constraints else None
    if not pivot or not aim:
        raise ValueError("move wants a camera made with frame()")
    n = max(1, round(seconds * fps)) if kind != "hold" or hand or seconds else 1; a, b = 1, n; scene.frame_start, scene.frame_end, scene.render.fps = 1, n, fps; bpy.context.view_layer.update(); at = cam.matrix_world.translation.copy(); mid = aim.location.copy(); off = at - mid; loc = cam.location.copy(); right = off.cross(Vector((0, 0, 1))).normalized() * -1
    if kind == "turntable" and things:
        table = bpy.data.objects.new("Turntable", None); table.location = mid; scene.collection.objects.link(table); bpy.context.view_layer.update()
        for o in things:
            o.parent = table; o.matrix_parent_inverse = table.matrix_world.inverted()
        key(table, "rotation_euler", [(1, 0.0), (n + 1, math.radians(amount or 360))], False, 2)
    elif kind == "turntable":
        key(pivot, "rotation_euler", [(1, 0.0), (n + 1, math.radians(amount or 360))], False, 2)
    elif kind == "orbit":
        g = math.radians(amount or 40); key(pivot, "rotation_euler", [(a, -g / 2), (b, g / 2)], ease, 2)
    elif kind in ("push", "pull"):
        v = off * (amount or .25); key(cam, "location", [(a, loc), (b, loc - v)] if kind == "push" else [(a, loc - v), (b, loc)], ease)
    elif kind == "crane":
        v = Vector((0, 0, off.length * (amount or .4))); key(cam, "location", [(a, loc), (b, loc + v)], ease)
    elif kind == "slide":
        v = right * off.length * (amount or .3); key(cam, "location", [(a, loc - v / 2), (b, loc + v / 2)], ease)
    elif kind == "zoom":
        key(cam.data, "lens", [(a, cam.data.lens), (b, cam.data.lens / (1 - min(.9, amount or .25)))], ease)
    elif kind == "dolly_zoom":
        d0, l0 = off.length, cam.data.lens; key(cam, "location", [(a, loc), (b, loc + off * (amount or .8))], ease); f = cam.data.driver_add("lens").driver; v = f.variables.new(); v.name, v.type = "d", "LOC_DIFF"; v.targets[0].id, v.targets[1].id = cam, aim; f.expression = f"{l0:.5f}*d/{d0:.6f}"
    if hand:  # the aim wanders a little: the camera follows it, as a person would
        aim.keyframe_insert("location", frame=1)
        for i, c in enumerate(curves(aim)):
            m = c.modifiers.new("NOISE"); m.scale, m.strength, m.phase, m.depth = 26 * fps / 24, off.length * .010 * hand, 13.7 * i + 2, 1
    scene.frame_set(1); return cam


# ---------- light ----------
def panel(scene, c, r, side, height, away, size, level, kelvin=6500, name="Light", stretch=None):
    """level: how bright a white card at the subject gets from it (1 is white). Power follows from distance and size, so a watch and a house look the same."""
    d = around(side, height); far = r * away; o = looks.light(scene, c + d * far, 10, size * r, aim=c); o.name = o.data.name = name; l = o.data
    if stretch:
        l.shape = "RECTANGLE"; l.size, l.size_y = size * r, size * r * stretch
    a = (l.size * (l.size_y if stretch else l.size)); l.energy = level * math.pi ** 2 * far ** 2 * (1 + a / (math.pi * far ** 2)); l.use_temperature, l.temperature = True, kelvin; return o


def room(scene, colour="#0b0c0e", strength=1.0, seen=None):
    """An even light from everywhere. seen: what the camera sees instead of it."""
    from graph import Graph
    g = Graph.world(scene); b = g.node("Background", Color=colour, Strength=strength)
    if seen:
        n = g.raw("ShaderNodeMixShader"); g.put(n.inputs[0], g.node("LightPath")["Is Camera Ray"]); g.put(n.inputs[1], b); g.put(n.inputs[2], g.node("Background", Color=seen, Strength=1.0)); b = type(b)(g, n.outputs[0])
    g.surface(b); return g


SUN = {60: (4.0, (1, .86, .68)), 35: (3.7, (1, .83, .61)), 20: (3.2, (1, .78, .49)), 6: (1.4, (1, .55, .16)), 1: (.19, (1, .22, .02))}  # height in degrees: strength in W/m2 and colour behind the air, next to a sky of strength .0285


def sun(scene, c, r, height=35, side=-55, level=1.0, overcast=0.0):
    """Sun and sky in their real proportion: low sun is weak, red and leaves blue shadows. Then all of it as bright as the picture needs.
    overcast: 0 clear, 1 no sun any more. Below 0 degrees only the blue sky is left."""
    from graph import Graph
    ks = sorted(SUN); h = max(ks[0], min(ks[-1], height)); a = max(k for k in ks if k <= h); b = min(k for k in ks if k >= h); f = 0 if a == b else (h - a) / (b - a); S = SUN[a][0] * (1 - f) + SUN[b][0] * f; tint = [x * (1 - f) + y * f for x, y in zip(SUN[a][1], SUN[b][1])]; gain = level * math.pi * (.9 if height > 0 else 26.0) / (S + .55)
    g = Graph.world(scene); n = g.raw("ShaderNodeTexSky"); n.sky_type = "MULTIPLE_SCATTERING"; n.sun_disc = False; n.sun_elevation = math.radians(height); n.sun_rotation = math.radians(180 - side); from graph import Val; blue = Val(g, n.outputs[0])
    if overcast:
        blue = g.mix(overcast * .85, blue, (22.0, 23.5, 25.5))
    g.surface(g.node("Background", Color=blue, Strength=.0285 * gain)); l = bpy.data.lights.new("Sun", "SUN"); l.angle = math.radians(.53 + overcast * 25); l.energy = S * gain * (1 - overcast) if height > 0 else 0; l.color = tint; o = bpy.data.objects.new("Sun", l); scene.collection.objects.link(o)
    o.location = c + around(side, max(height, 1)) * r * 6; o.rotation_euler = (c - o.location).to_track_quat("-Z", "Y").to_euler(); return o


def fog(scene, visibility=150.0, height=None, glow=.6, size=None, colour="#ffffff"):
    """Air you can see. visibility: metres until things are gone (2000 haze, 500 mist, 150 fog, 40 thick). height: metres after which ground fog thins out.
    glow: how much light shines forward through it (halos and beams of light)."""
    from graph import Graph
    o = [x for x in scene.objects if x.type in ("MESH", "CURVE") and x.name.split(".")[0] != "Floor"]; lo, hi = bounds(o); c = (lo + hi) / 2; far = (scene.camera.matrix_world.translation - c).length if scene.camera else 0
    r = size or max((hi - lo).length * 1.6, far * 1.5)  # no bigger than needed: outside light has to get through all of it
    g = Graph.material("Fog"); d = 3.912 / visibility
    if height:
        z = g.position().z - float(lo.z); d = g.node("Math", operation="EXPONENT", **{"Value": z._m("MAXIMUM", 0.0) * (-1.0 / height)}) * d
    g.volume(g.node("VolumePrincipled", Color=colour, Density=d, Anisotropy=glow)); me = bpy.data.meshes.new("Fog"); v = [(x * r, y * r, z * r) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]; me.from_pydata(v, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]); me.materials.append(g.m)
    lost = min(20.0, math.exp(3.912 / visibility * (min(r, height * 2) if height else r)))  # sun and sky come from outside: give back what the way through the fog takes
    for x in scene.objects:
        if x.type == "LIGHT" and x.data.type == "SUN":
            x.data.energy *= lost
    for x in (scene.world.node_tree.nodes if scene.world and scene.world.node_tree else ()):
        if x.type == "BACKGROUND" and not x.inputs["Strength"].is_linked:
            x.inputs["Strength"].default_value *= lost
    b = bpy.data.objects.new("Fog", me); b.location = c; b.display_type = "WIRE"; scene.collection.objects.link(b); return b


def rig(scene, things, kind="product", side=0.0, level=1.0, back=None):
    """Lights for these things. side: where the camera stands (as in frame), so the key is never frontal. back: colour behind them."""
    if kind not in RIGS:
        raise ValueError(f"no light {kind}. Lights: {', '.join(RIGS)}")
    lo, hi = bounds(things); c = (lo + hi) / 2; r = max((hi - lo).length / 2, 1e-4); L, s = level, side; P = lambda *a, **k: panel(scene, c, r, *a, **k)
    if kind == "product":
        room(scene, "#e4e6ea", .62 * L, back or "#e9e9ea"); return [P(s - 25, 62, 3.6, 3.4, .5 * L, name="Key"), P(s - 78, 14, 3.2, .8, .26 * L, name="Strip left", stretch=4), P(s + 78, 14, 3.2, .8, .2 * L, name="Strip right", stretch=4), P(s + 165, 40, 3.4, 1.4, .5 * L, name="Rim", stretch=.5)]
    if kind == "three":
        room(scene, "#50555e", .12 * L, back or "#26282c"); return [P(s - 42, 36, 3.2, 1.5, .75 * L, 5200, name="Key"), P(s + 48, 12, 3.6, 2.6, .10 * L, 7200, name="Fill"), P(s - 150, 34, 3.2, 1.0, .85 * L, 6000, name="Rim")]
    if kind == "window":
        room(scene, "#5c6470", .10 * L, back or "#3a3d42"); return [P(s - 82, 22, 3.4, 2.2, 1.5 * L, 6800, name="Window", stretch=1.5), P(s + 85, 8, 4.5, 4.0, .05 * L, 4200, name="Bounce")]
    if kind == "dark":
        room(scene, "#000000", 0.0, back or "#050506"); only = bpy.data.collections.new("Rig targets"); [only.objects.link(o) for o in things]; lit = [P(s - 128, 24, 3.0, .7, .9 * L, name="Rim left", stretch=3.5), P(s + 135, 18, 3.0, .7, .55 * L, name="Rim right", stretch=3.5), P(s - 20, 80, 3.4, 1.6, .035 * L, name="Breath")]
        for o in lit[:2]:  # the rims touch the things, not the floor beside them
            o.light_linking.receiver_collection = only
        return lit
    if kind == "night":
        room(scene, "#16233d", .10 * L, back or "#05070c"); return [P(s - 118, 38, 4.0, .5, .42 * L, 8500, name="Moon"), P(s + 60, 10, 2.6, .5, .5 * L, 2300, name="Lamp")]
    how = {"sun": (38, 0), "golden": (7, 0), "overcast": (45, .97), "dusk": (-3, 0)}[kind]; return [sun(scene, c, r, how[0], s - 45, L, how[1])]


def flicker(light, amount=.3, speed=1.0, seed=0, fps=24):
    """Fire, a bad tube, a screen in the dark: the light breathes by that part of its strength. Only on one or two lights of a scene."""
    l = light.data; l.keyframe_insert("energy", frame=1); c = next(x for x in curves(l) if x.data_path == "energy")
    for scale, part in ((9, .65), (2.6, .35)):
        m = c.modifiers.new("NOISE"); m.scale, m.strength, m.phase, m.depth = scale * fps / 24 / speed, l.energy * amount * 2 * part, seed * 17.3 + scale, 1
    return light


# ---------- floor ----------
def ground(scene, things, colour="#d9d9da", rough=.55, sweep=True, side=0.0):
    """colour: a colour, or a photo texture of the libraries. What they stand on: a floor that bends up into the wall behind, so there is no horizon line."""
    lo, hi = bounds(things); c = (lo + hi) / 2; r = (hi - lo).length / 2; w, front, back, up, bend = r * (60 if sweep else 1500), -r * (40 if sweep else 1500), r * 9, r * 30, r * 5; pts = [(front, 0.0)] + ([(back + bend * math.sin(a), bend - bend * math.cos(a)) for a in (math.pi / 2 * i / 24 for i in range(25))] + [(back + bend, up)] if sweep else [(r * 1500, 0.0)])  # outside it reaches the horizon
    me = bpy.data.meshes.new("Floor"); v = [(x, y, z) for y, z in pts for x in (-w, w)]; me.from_pydata(v, [], [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(pts) - 1)]); [setattr(f, "use_smooth", True) for f in me.polygons]
    if colour.startswith("#"):
        from graph import Graph
        g = Graph.material("Floor"); g.surface(g.node("BsdfPrincipled", Base_Color=colour, Roughness=rough, Specular_IOR_Level=.4)); me.materials.append(g.m)
    else:  # a photo texture of the libraries
        import assets
        me.materials.append(assets.skin("Floor", colour, vary=.3))
    o = bpy.data.objects.new("Floor", me); scene.collection.objects.link(o); o.location = (c.x, c.y, lo.z - r * .0005); o.rotation_euler.z = math.radians(side); return o


# ---------- judging ----------
def shown_by(o):
    """The objects a scatter puts down."""
    out = []
    for n in o.modifiers["Scatter"].node_group.nodes:
        for s in n.inputs:
            if s.type == "COLLECTION" and s.default_value:
                out += list(s.default_value.all_objects)
            elif s.type == "OBJECT" and s.default_value and not s.is_linked:
                out.append(s.default_value)
    return out


def drawn(scene, things, w, h):
    """The same by a quick plain picture of only these things: with thousands of copies much faster than looking point by point."""
    import tempfile
    s = bpy.data.scenes.new("Mask"); s.camera = scene.camera; s.frame_set(scene.frame_current); [s.collection.objects.link(o) for o in {*things, scene.camera, *(p for o in things for p in [o.parent] if p)}]; r = s.render; r.engine = "BLENDER_WORKBENCH"; r.resolution_x, r.resolution_y, r.resolution_percentage, r.film_transparent = w, h, 100, True; s.display.render_aa = "OFF"; r.image_settings.file_format, r.image_settings.color_mode = "PNG", "RGBA"
    f = os.path.join(tempfile.gettempdir(), f"mask{os.getpid()}.png"); r.filepath = f; bpy.ops.render.render(write_still=True, scene=s.name); im = bpy.data.images.load(f, check_existing=False); a = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(a); bpy.data.images.remove(im); bpy.data.scenes.remove(s); os.remove(f); return a.reshape(h, w, 4)[::-1, :, 3] > .5


def seen(scene, things, w=240):
    """Which part of the picture they cover (0 or 1 per cell), by looking through the camera."""
    cam = scene.camera; r = scene.render; h = max(2, round(w * r.resolution_y / r.resolution_x))
    if any(o.get("kit copies") for o in scene.objects):
        return drawn(scene, things, w, h)
    dg = bpy.context.evaluated_depsgraph_get(); m = cam.matrix_world.copy(); f = cam.data.view_frame(scene=scene); tr, br, bl, tl = [m @ p for p in f]; names = {o.name for o in things} | {q.name for o in things if o.instance_collection for q in o.instance_collection.all_objects} | {q.name for o in things if o.get("kit copies") for q in shown_by(o)}; at = m.translation; out = np.zeros((h, w), bool)
    for y in range(h):
        a, b = tl.lerp(bl, (y + .5) / h), tr.lerp(br, (y + .5) / h)
        for x in range(w):
            p = a.lerp(b, (x + .5) / w); hit, _, _, _, o, _ = scene.ray_cast(dg, at, (p - at).normalized()); out[y, x] = hit and o is not None and (o.name in names or o.original.name in names)
    return out


def shown(a):
    a = np.clip(a, 0, 1); return np.where(a <= .0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - .055)


def pixels(path, w=None):
    im = bpy.data.images.load(path, check_existing=False); W, H = im.size; a = np.empty(W * H * 4, np.float32); im.pixels.foreach_get(a); a = a.reshape(H, W, 4)[::-1, :, :3]
    if im.is_float:  # 16 bit files arrive as light, not as what the eye sees
        a = shown(a)
    bpy.data.images.remove(im)
    if w and w < W:
        h = max(1, round(H * w / W)); ys = np.linspace(0, H, h + 1).astype(int); xs = np.linspace(0, W, w + 1).astype(int); a = np.add.reduceat(np.add.reduceat(a, ys[:-1], 0), xs[:-1], 1) / (np.diff(ys)[:, None, None] * np.diff(xs)[None, :, None])
    return a


def grow(m, n):
    for _ in range(n):
        m = m | np.roll(m, 1, 0) | np.roll(m, -1, 0) | np.roll(m, 1, 1) | np.roll(m, -1, 1)
    return m


def judge(scene, path, things):
    """Numbers a lighting artist checks by eye: does it stand out, is there form, does anything burn out. say is empty when all is well."""
    big = pixels(path); lum = lambda a: a @ np.array([.2126, .7152, .0722]); burnt = float((big.min(2) > .992).mean()); m = seen(scene, things); a = lum(pixels(path, m.shape[1]))[:m.shape[0], :m.shape[1]]; m = m[:a.shape[0], :a.shape[1]]; say = []
    if m.mean() < .002:
        return {"subject": 0.0, "say": ["the subject is not in the picture"]}
    near = grow(m, 10) & ~grow(m, 1); s, b = float(a[m].mean()), float(a[near].mean()) if near.any() else 0.0; lo, hi = np.percentile(a[m], [4, 96]); edge = m & grow(~m, 1); out = grow(m, 2) & ~m; blur = lambda x, k: sum(np.roll(np.roll(np.where(k, x, 0), i, 0), j, 1) for i in (-2, -1, 0, 1, 2) for j in (-2, -1, 0, 1, 2)) / np.maximum(1, sum(np.roll(np.roll(k.astype(float), i, 0), j, 1) for i in (-2, -1, 0, 1, 2) for j in (-2, -1, 0, 1, 2)))
    merge = float((np.abs(blur(a, m) - blur(a, out))[edge] < .04).mean()) if edge.any() else 0.0; cut = bool(m[0].any() or m[-1].any() or m[:, 0].any() or m[:, -1].any())
    if abs(s - b) < .10 and merge > .35:
        say.append(f"it melts into the background: {s:.2f} against {b:.2f}, {merge:.0%} of the outline lost. Darken or brighten what is behind it, or add a rim")
    if (hi - lo) / max(hi, .25) < .3:
        say.append(f"flat: its darkest side has {lo / max(hi, 1e-6):.0%} of the light of its brightest. Move the key further to the side or dim the fill")
    white = float((big[..., :].min(2) > .992)[np.repeat(np.repeat(m, max(1, big.shape[0] // m.shape[0]), 0), max(1, big.shape[1] // m.shape[1]), 1)[:big.shape[0], :big.shape[1]]].mean()) if big.shape[0] >= m.shape[0] and np.repeat(np.repeat(m, max(1, big.shape[0] // m.shape[0]), 0), max(1, big.shape[1] // m.shape[1]), 1).shape == big.shape[:2] else burnt
    if white > .02:
        say.append(f"{white:.0%} of it is burnt out to white: lower the light or the exposure")
    if hi < .25:
        say.append("the whole subject is dark: more key, or more exposure")
    if cut:
        say.append("it is cut off at the edge of the picture")
    return {"subject": round(float(m.mean()), 3), "brightness": round(s, 2), "behind": round(b, 2), "range": round(float(hi - lo), 2), "outline_lost": round(merge, 2), "burnt": round(white, 3), "say": say}


# ---------- a model, shown ----------
def stage(name, light="product", side=30.0, height=12.0, fill=.72, lens=60.0, across=0.0, fstop=None, floor="auto", level=1.0, visibility=None, turn=None, width=1920, tall=1080):
    """Finished copies of a kit model in a scene of its own, with floor, light and camera. light: one of RIGS or a sky of the libraries (turn: its
    direction in degrees). floor: a colour, a photo texture, none or auto. Returns scene, things."""
    import kit
    obs = kit.visible(name); s = bpy.data.scenes.new("Shot"); things = []
    for o in obs:
        n = kit.stand_in(o); s.collection.objects.link(n); things.append(n)
    if not things:
        raise kit.Bad("nothing to show")
    bpy.context.window.scene = s; bpy.context.view_layer.update(); s.render.resolution_x, s.render.resolution_y = width, tall; outside = light in ("sun", "golden", "overcast", "dusk") or light not in RIGS; shade = {"product": "#dcdcdd", "dark": "#131415", "three": "#5a5d62", "window": "#6b6a68", "night": "#4a4a4a"}.get(light, "#8b8881")
    if floor != "none":
        ground(s, things, shade if floor == "auto" else floor, .5 if light in ("dark", "night") else .6, sweep=not outside, side=side)
    if light in RIGS:
        rig(s, things, light, side=side, level=level)
    else:  # a photographed sky
        import assets
        assets.sky(s, light, level, side, turn)
    frame(s, things, side, height, fill, lens, across, fstop=fstop)
    if visibility:
        fog(s, visibility)
    return s, things


def leaves(scene, things, every=6):
    """The first second at which part of them leaves the picture, or None."""
    from bpy_extras.object_utils import world_to_camera_view as view
    pts = [Vector(p) for p in points(things)[::max(1, len(points(things)) // 400)]]
    for f in range(scene.frame_start, scene.frame_end + 1, every):
        scene.frame_set(f); bpy.context.view_layer.update()
        if any(not (0 <= q.x <= 1 and 0 <= q.y <= 1) or q.z <= 0 for q in (view(scene, scene.camera, p) for p in pts)):
            scene.frame_set(1); return round((f - 1) / scene.render.fps, 1)
    scene.frame_set(1); return None
