"""Drawn instead of photographed: flat light in a few steps, hard shadows, lines. For any scene; what it looks like exactly is up to the knobs.

    dress(scene, things, look="toon", steps=2, line=2.5, shadow="#8a86b8")      look: toon (colour) or ink (paper, lines and hatching)

Uses the quick engine, because only that can turn light into flat colour. Lines are real strokes (Grease Pencil): outline, edges and where things meet."""

import math

import bpy
from mathutils import Vector

from graph import Graph, Val, absolute, clamp, frac, high, hexcol

LOOKS = {"real": "as photographed", "toon": "flat colours in steps, hard shadows, outlines", "ink": "paper, black lines, shadows hatched by hand"}


def steps_of(g, v, n, soft=.012):
    """Smooth light in n flat steps, 0 to 1."""
    out = None
    for i in range(n - 1):
        t = .16 + .46 * i / max(1, n - 2) if n > 2 else .30; q = g.spread(v, t - soft, t + soft, 0.0, 1.0 / (n - 1), smooth=True); out = q if out is None else out + q
    return out


def flat(m, look, steps, shadow, shine, paper, ink, size):
    """One material as flat colour. Its own colour, pictures and holes (leaves) stay."""
    if not m or not m.node_tree or m.get("drawn"):
        return
    p = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None); out = next((n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if not p or not out:
        return
    g = Graph(m.node_tree, ("ShaderNode", "")); g.count = 90; now = lambda s: Val(g, p.inputs[s].links[0].from_socket) if p.inputs[s].is_linked else tuple(p.inputs[s].default_value) if hasattr(p.inputs[s].default_value, "__len__") else p.inputs[s].default_value; colour, alpha = now("Base Color"), now("Alpha"); glows = not p.inputs["Emission Strength"].is_linked and p.inputs["Emission Strength"].default_value > 0
    lit = g.node("RGBToBW", Color=g.node("ShaderToRGB", Shader=g.node("BsdfDiffuse", Color="#ffffff"))); s = steps_of(g, lit, max(2, steps))
    if glows:
        c = now("Emission Color")
    elif look == "ink":
        w = g.node("TexCoord")["Window"]; r = bpy.context.scene.render; x, y = w.x * (r.resolution_x / r.resolution_y), w.y; dark = 1.0 - clamp(lit * 1.5); wave = g.noise(g.vec(x * 3, y * 3, 0.0), 2.0) * .03; one = absolute(frac((x + y + wave) * size) - .5) * 2.0; two = absolute(frac((x - y + wave) * size) - .5) * 2.0; hatch = high((one > 1.0 - (dark - .25) * .8) * (dark > .3), (two > 1.0 - (dark - .7) * 1.4) * (dark > .72)); c = g.mix(hatch, paper, ink)
    else:
        c = g.mix(s, g.mix(1.0, colour, shadow, "MULTIPLY"), colour)
        if shine and not p.inputs["Roughness"].is_linked and p.inputs["Roughness"].default_value < .45 or shine and p.inputs["Roughness"].is_linked and m.roughness < .45:
            c = g.mix((g.node("RGBToBW", Color=g.node("ShaderToRGB", Shader=g.node("BsdfAnisotropic", Color="#ffffff", Roughness=.22))) > .75) * .75, c, "#ffffff")
    e = g.node("Emission", Color=c, Strength=1.0)
    if isinstance(alpha, Val) or alpha < .999:
        n = g.raw("ShaderNodeMixShader"); g.put(n.inputs[0], (alpha > .5) if isinstance(alpha, Val) else alpha); g.put(n.inputs[1], g.node("BsdfTransparent")); g.put(n.inputs[2], e); e = Val(g, n.outputs[0])
    m.node_tree.links.new(e.s, out.inputs["Surface"]); m["drawn"] = 1


def lines(scene, things, width, colour, loose=0.0, crease=50):
    """Strokes around and across the things, as thick as asked in pixels at their distance. loose: how much a hand shakes."""
    c = bpy.data.collections.new("Lines of"); scene.collection.children.link(c); [c.objects.link(o) for o in things if o.type == "MESH" and not o.get("kit copies")]; gp = bpy.data.grease_pencils.new("Lines"); gp.layers.new("Lines").frames.new(scene.frame_start) if not len(gp.layers) else None; o = bpy.data.objects.new("Lines", gp); scene.collection.objects.link(o); m = bpy.data.materials.new("Line")
    if not m.is_grease_pencil:
        bpy.data.materials.create_gpencil_data(m)
    m.grease_pencil.color = hexcol(colour); m.grease_pencil.show_stroke = True; gp.materials.append(m); a = o.modifiers.new("Lines", "LINEART"); a.source_type, a.source_collection, a.target_layer, a.target_material = "COLLECTION", c, "Lines", m; a.use_contour = a.use_crease = a.use_intersection = a.use_material = True; a.use_loose = False; a.crease_threshold = math.radians(180 - crease) if a.crease_threshold > math.pi / 2 else math.radians(crease)
    cam = scene.camera; import shots
    lo, hi = shots.bounds(things); z = max(.01, (cam.matrix_world.translation - (lo + hi) / 2).length); px = z / (cam.data.lens / cam.data.sensor_width * max(scene.render.resolution_x, scene.render.resolution_y)); a.radius = a.stroke_depth_offset = px * width  # measured: a stroke comes out as wide as this
    if loose:
        n = o.modifiers.new("Hand", "GREASE_PENCIL_NOISE"); n.factor, n.factor_thickness, n.noise_scale = .05 * loose, .6 * loose, .12; n.use_random = False
    return o


def dress(scene, things, look="toon", steps=2, line=2.5, shadow="#8c88b4", back=None, ink="#17151a", paper="#f3efe6", shine=True, loose=None, side=-45.0, height=42.0):
    """Everything of the scene drawn. line: pixels (0: none). shadow: what colour the shade is multiplied with. Its own single light, from side and height
    seen from the front."""
    if look not in LOOKS:
        raise ValueError(f"looks are {', '.join(LOOKS)}")
    for o in [o for o in scene.objects if o.type == "LIGHT"]:
        bpy.data.objects.remove(o)
    import shots
    l = bpy.data.lights.new("Key", "SUN"); l.energy, l.angle = math.pi, math.radians(.4); o = bpy.data.objects.new("Key", l); scene.collection.objects.link(o); o.rotation_euler = (-shots.around(side, height)).to_track_quat("-Z", "Y").to_euler(); shots.room(scene, "#000000", 0.0, back or (paper if look == "ink" else "#cfd6dd"))
    mats = {s.material for q in scene.objects for s in getattr(q, "material_slots", ()) if s.material} | {s.material for q in scene.objects if q.instance_collection for k in q.instance_collection.all_objects for s in k.material_slots if s.material} | {s.material for q in things if q.get("kit copies") for k in shots.shown_by(q) for s in getattr(k, "material_slots", ()) if s.material}
    for m in mats:
        flat(m, look, steps, shadow, shine, paper, ink, 62.0)
    if line:
        lines(scene, things, line, ink, (.35 if look == "ink" else 0.0) if loose is None else loose)
    r, e = scene.render, scene.eevee; r.engine = "BLENDER_EEVEE"; scene.view_settings.view_transform = "Standard"; e.taa_render_samples = 48; e.use_raytracing = False; e.use_shadows = True; r.film_transparent = False; r.image_settings.file_format = "PNG"; return scene
