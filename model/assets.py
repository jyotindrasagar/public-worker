"""Library things inside Blender, the light way: a model stays in its own file and is only pointed at, every copy shares it, and how sharp and how
detailed it is follows from how large it is in the picture. Nothing in the user's libraries is ever changed.

    bring("fern_02")                    its variants as collections to instance: a, b, c...
    part("Oak", "bq_Tree_Quercus-robur_A_summer")   one empty that shows it: a few bytes, whatever the tree weighs
    skin("Wall", "brick_wall_006")      a photo texture at real size, no UVs needed
    sky(scene, "kloofendal_43d_clear", level=1)     light and backdrop from a photographed sky
    sharpen(scene)                      before a render: fetches textures as sharp as the camera needs and the right level of detail"""

import json
import math
import os
import re

import bpy
import numpy as np
from mathutils import Matrix, Vector

import library
from graph import Graph, Val, clamp


# ---------- models ----------
def _named(path, kind):
    """What a .blend holds, without loading it."""
    with bpy.data.libraries.load(path, link=True, assets_only=False) as (src, _):
        return list(getattr(src, kind))


def _link(path, kind, names):
    """Points at things in another file; asking again gives the same ones."""
    have = {(os.path.normcase(bpy.path.abspath(x.library.filepath)), x.name): x for x in getattr(bpy.data, kind) if x.library}; key = os.path.normcase(path); miss = [n for n in names if (key, n) not in have]
    if miss:
        with bpy.data.libraries.load(path, link=True) as (_, dst):
            setattr(dst, kind, list(miss))  # Blender puts the things themselves into this list
        have.update({(key, n): x for n, x in zip(miss, getattr(dst, kind)) if x})
    return [have[(key, n)] for n in names if (key, n) in have]


def _wrap(name, objects, offset=(0, 0, 0)):
    c = bpy.data.collections.new(name)
    for o in objects:
        c.objects.link(o)
    c.instance_offset = offset; return c


def bring(name, variant=None):
    """[collections to instance], one per variant. Each knows its library name and its levels of detail."""
    r = library.wanted(name, "model"); name = r["name"]; old = [c for c in bpy.data.collections if c.get("library") == name and not c.library]
    if not old:
        path = library.model(name)[0]
        if not path.lower().endswith(".blend"):
            old = [_wrap("lib " + name, _import(path))]
        elif r.get("inside"):
            old = _own(r, path)
        else:
            old = _haven(name, path)
        for c in old:
            c["library"] = name
    if variant:
        pick = [c for c in old if c.get("variant") == variant]
        if not pick:
            raise library.Missing(f"{name} has the variants {', '.join(c.get('variant', '?') for c in old)}")
        return pick
    return old


def _own(r, path):
    want = r["inside"][1]
    for kind in dict.fromkeys((r["inside"][0], "collections", "objects")):
        got = _link(path, kind, [want]) if want in _named(path, kind) else []
        if got:
            alone = got if kind == "objects" else [o for o in got[0].all_objects if not o.parent]  # wherever it stands in its own file, here it stands on its spot
            c = _wrap("lib " + r["name"], got if kind == "objects" else [], alone[0].location if len(alone) == 1 else got[0].instance_offset)
            if kind == "collections":
                c.children.link(got[0])
            return [c]
    raise library.Missing(f"{want} is not in {os.path.basename(path)} any more: refresh the index (studio_library refresh)")


def _haven(name, path):
    """Poly Haven: one object per variant and level of detail, laid out in a row; LOD0 is the finest."""
    names = _named(path, "objects"); sets = {}
    for n in names:
        m = re.match(rf"{re.escape(name)}(?:_(.+?))?(?:_LOD(\d))?$", n)
        if m and "geometry_nodes" not in n and "geonodes" not in n:
            sets.setdefault(m[1] or "", {})[int(m[2] or 0)] = n
    whole = {k: v for k, v in sets.items() if not re.search(r"leaves|trunk|twig|branch", k)} or sets; out = []
    for v, lods in sorted(whole.items()):
        first = lods[max(lods)]; o = _link(path, "objects", [first])
        if not o or o[0].type != "MESH":
            continue
        c = _wrap(f"lib {name}{' ' + v if v else ''}", o, o[0].location); c["variant"] = v; c["lods"] = json.dumps(lods); c["lod"] = max(lods); out.append(c)
    if not out:  # several parts that belong together
        o = [x for x in _link(path, "objects", names) if x.type in ("MESH", "CURVE")]; out = [_wrap("lib " + name, o)]
    return out


def _import(path):
    before = set(bpy.data.objects); e = path.lower().rsplit(".", 1)[-1]; {"obj": bpy.ops.wm.obj_import, "glb": bpy.ops.import_scene.gltf, "gltf": bpy.ops.import_scene.gltf, "fbx": bpy.ops.wm.fbx_import}[e](filepath=path); new = [o for o in bpy.data.objects if o not in before]
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
    return new


def part(name, thing, variant=None, col=None):
    c = bring(thing, variant)[0]; o = bpy.data.objects.new(name, None); o.instance_type, o.instance_collection = "COLLECTION", c; o.empty_display_size = .1; (col or bpy.context.scene.collection).objects.link(o); return o


def box(c):
    """Size of a wrapped collection, from the bounds Blender keeps (nothing is evaluated)."""
    pts = [o.matrix_world @ Vector(q) - Vector(c.instance_offset) if o.library is None else Matrix.LocRotScale(o.location, o.rotation_euler, o.scale) @ Vector(q) - Vector(c.instance_offset) for o in c.all_objects if o.type == "MESH" and not o.parent for q in o.bound_box] or [o.matrix_world @ Vector(q) - Vector(c.instance_offset) for o in c.all_objects if o.type == "MESH" for q in o.bound_box] or [Vector((0, 0, 0))]
    return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def tris(c):
    return sum(len(o.data.loops) - 2 * len(o.data.polygons) for o in c.all_objects if o.type == "MESH")


# ---------- photo textures ----------
def skin(name, texture, scale=1.0, turn=0.0, tip=0.0, bump=1.0, res="1k", tag=None, vary=.16):
    """A material from a photo texture, wrapped from three sides in object space at its real size. scale 2: twice as large. bump: how deep the relief is.
    turn: rotates it on floors, tip: on walls facing the front. vary: large soft patches, so that the repeating does not show."""
    maps, tile, took = library.texture(texture, res); g = Graph.material(name); m = g.m; m["library"], m["tile"], m["res"] = library.info(texture)["name"], tile * scale, took
    p = g.raw("ShaderNodeBsdfPrincipled"); g.surface(Val(g, p.outputs[0])); at = g.node("TexCoord")["Object"] / (tile * scale)
    for deg, axis in ((turn, "Z_AXIS"), (tip, "Y_AXIS")):
        if deg:
            at = g.node("VectorRotate", Vector=at, Angle=math.radians(deg), rotation_type=axis)

    def shot(part, colour):
        n = g.raw("ShaderNodeTexImage"); n.name = n.label = part; n.projection, n.projection_blend = "BOX", .18; n.image = picture(maps[part], colour); g.put(n.inputs[0], at); return Val(g, n.outputs["Color"])
    c = shot("color", True)
    if "arm" in maps:
        s = g.node("SeparateColor", Color=shot("arm", False)); ao, rough, metal = s["Red"], s["Green"], s["Blue"]
    else:
        ao, rough, metal = (shot(k, False) if k in maps else None for k in ("ao", "rough", "metal"))
    if ao is not None:  # photos are taken without shadows in the joints: give half of them back
        f = .5 + ao * .5; c = g.mix(1.0, c, g.vec(f, f, f), "MULTIPLY")
    if vary:
        big = g.node("TexNoise", Vector=at, Scale=.31, Detail=2.0)["Factor"]; f = 1.0 + (big - .5) * vary * 2; c = g.mix(1.0, c, g.vec(f, f, f), "MULTIPLY")
    g.put(p.inputs["Base Color"], c)
    for k, v in (("Roughness", rough), ("Metallic", metal)):
        if v is not None:
            g.put(p.inputs[k], v)
    if "height" in maps and bump > 0:  # relief from heights: right from every side, which a normal map without UVs is not
        g.put(p.inputs["Normal"], g.node("Bump", Height=shot("height", False), Strength=.8, Distance=tile * scale * .012 * bump))
    if tag:
        m["kit"] = tag
    m.diffuse_color = (*mean(maps["color"]), 1); return m


def picture(path, colour):
    im = bpy.data.images.load(path, check_existing=True); want = "sRGB" if colour else "Non-Color"
    if im.colorspace_settings.name != want and not (colour and im.is_float):
        im.colorspace_settings.name = want
    return im


def mean(path):
    im = bpy.data.images.load(path, check_existing=True); c = im.copy(); c.scale(8, 8); a = np.array(c.pixels[:]).reshape(-1, 4)[:, :3].mean(0); bpy.data.images.remove(c); return [float(x) for x in a ** 2.2]


def ready(name, material, tag=None):
    """A ready-made material of a library: a copy of its own, so it can be changed here."""
    r = library.wanted(material, "material"); path, want = r["file"], r["inside"][1]
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if want not in src.materials:
            raise library.Missing(f"{want} is not in {os.path.basename(path)} any more: refresh the index")
        dst.materials = [want]
    m = dst.materials[0]; m.name = name
    if tag:
        m["kit"] = tag
    return m


# ---------- skies ----------
def sky(scene, name, level=1.0, side=0.0, turn=None, res="2k"):
    """A photographed sky as light and backdrop. As bright as asked, whatever the file's own scale; its sun comes from the front left of the camera
    (side: where that stands), or turn it yourself in degrees."""
    path, took = library.sky(name, res); im = picture(path, False); im.colorspace_settings.name = "Linear Rec.709"; small = im.copy(); small.scale(256, 128); a = np.empty(256 * 128 * 4, np.float32); small.pixels.foreach_get(a); bpy.data.images.remove(small); lum = np.nan_to_num(a.reshape(128, 256, 4)[..., :3] @ np.array([.2126, .7152, .0722]))
    el = (np.arange(128) + .5) / 128 * math.pi - math.pi / 2; az = (np.arange(256) + .5) / 256 * 2 * math.pi; E, A = np.meshgrid(el, az, indexing="ij"); d = np.stack([-np.cos(E) * np.cos(A), np.cos(E) * np.sin(A), np.sin(E)], -1); w = np.cos(E) * (math.pi / 128) * (2 * math.pi / 256)
    top = lum * (el > .02)[:, None]; best = np.argwhere(top >= top.max() * .5); sunny = d[best[:, 0], best[:, 1]].mean(0); faces = [np.array(v, float) / np.linalg.norm(v) for v in [(0, 0, 1), *[(math.cos(x), math.sin(x), .5) for x in np.arange(0, 2 * math.pi, math.pi / 4)]]]
    most = max(float((lum * w * np.clip(d @ f, 0, None)).sum()) for f in faces); g = Graph.world(scene); g.t.nodes.id_data["library"] = library.info(name)["name"]; n = g.raw("ShaderNodeTexEnvironment"); n.name = "sky"; n.image = im
    if turn is None:  # the sun of the picture to 45 degrees left of the camera; -y is the front
        have = math.atan2(sunny[1], sunny[0]); want = math.atan2(-math.cos(math.radians(side - 45)), math.sin(math.radians(side - 45))); turn = math.degrees(have - want)
    g.put(n.inputs[0], g.node("VectorRotate", Vector=g.node("TexCoord")["Generated"], Angle=math.radians(turn), rotation_type="Z_AXIS")); g.surface(g.node("Background", Color=Val(g, n.outputs[0]), Strength=level * math.pi * 1.35 / max(most, 1e-6))); return {"sky": name, "res": took, "turn": round(turn, 1)}


# ---------- as sharp as the camera needs ----------
def placed(scene, most=40000):
    """[(collection shown, matrix)] of every library copy, also those a node setup scatters."""
    owner = {o.name_full: c for c in bpy.data.collections if c.get("library") and not c.library for o in c.all_objects}; out = []
    for i in bpy.context.evaluated_depsgraph_get().object_instances:
        if i.is_instance and i.object and i.object.original.name_full in owner and i.object.type == "MESH" and (i.object.original.parent is None or len(out) < most):
            out.append((owner[i.object.original.name_full], i.matrix_world.copy()))
    return out


def lens(scene):
    r, c = scene.render, scene.camera.data; return c.lens / c.sensor_width * max(r.resolution_x, r.resolution_y) * r.resolution_percentage / 100


def needs(scene, w=150):
    """What the camera asks for: {material: pixels per metre}, {collection: pixels per metre}, share of the picture that is sky."""
    cam = scene.camera; M = cam.matrix_world.copy(); f = lens(scene); r = scene.render; ahead = -(M.to_3x3() @ Vector((0, 0, 1))); near = {}
    for c, m in placed(scene):
        p = m.translation; z = (p - M.translation).dot(ahead); big = max(c.get("reach", 0) or _reach(c), .01) * max(m.to_scale()); q = M.inverted() @ p
        if z > -big and abs(q.x) < max(z, .1) * r.resolution_x / f / 2 * 1.1 + big and abs(q.y) < max(z, .1) * r.resolution_y / f / 2 * 1.1 + big:
            near[c] = max(near.get(c, 0), f / max(z - big * .4, .15))
    hidden = [o for o in scene.objects if o.instance_type == "COLLECTION" or any(k.type == "NODES" and k.node_group and k.node_group.name.startswith("Scatter") for k in o.modifiers)]; was = [o.hide_viewport for o in hidden]
    for o in hidden:
        o.hide_viewport = True
    bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get(); h = max(2, round(w * r.resolution_y / r.resolution_x)); tr, br, bl, tl = [M @ p for p in cam.data.view_frame(scene=scene)]; at = M.translation; hits, miss = {}, 0
    for y in range(h):
        a, b = tl.lerp(bl, (y + .5) / h), tr.lerp(br, (y + .5) / h)
        for x in range(w):
            d = (a.lerp(b, (x + .5) / w) - at).normalized(); ok, p, _, i, o, _ = scene.ray_cast(dg, at, d)
            if not ok:
                miss += 1; continue
            me = o.data; s = me.polygons[i].material_index if i < len(me.polygons) else 0; m = o.material_slots[s].material if s < len(o.material_slots) else None
            if m:
                hits.setdefault(m.original.name, []).append(f / max((p - at).dot(ahead), 1e-3))
    for o, v in zip(hidden, was):
        o.hide_viewport = v
    bpy.context.view_layer.update(); return {k: float(np.percentile(v, 97)) for k, v in hits.items()}, near, miss / (w * h)


def _reach(c):
    lo, hi = box(c); c["reach"] = (hi - lo).length / 2; return c["reach"]


def density(c):
    """Pixels per metre its textures would have if they were one pixel wide: how large the UVs are on the thing."""
    if not c.get("uv per metre"):
        area = uv = 0.0
        for o in c.all_objects:
            if o.type == "MESH" and o.data.uv_layers and o.data.uv_layers.active:
                me = o.data; n = len(me.polygons); pick = np.linspace(0, n - 1, min(n, 3000)).astype(int)
                for i in pick:
                    p = me.polygons[int(i)]; q = [me.uv_layers.active.data[l].uv for l in p.loop_indices]; area += p.area; uv += abs(sum(q[k - 1].x * q[k].y - q[k].x * q[k - 1].y for k in range(len(q)))) / 2
        c["uv per metre"] = math.sqrt(uv / area) if area > 0 and uv > 0 else 1.0
    return c["uv per metre"]


def sharpen(scene, frames=None, most="8k"):
    """Looks through the camera (at several frames of a move) and gives every texture the size it needs, not more, and every library model its
    level of detail. Only for the render: the user's file keeps the light ones. Says what it chose."""
    now = scene.frame_current; mats, cols, empty = {}, {}, 0.0
    for f in frames or [now]:
        scene.frame_set(f); bpy.context.view_layer.update(); a, b, c = needs(scene); empty = max(empty, c)
        for k, v in a.items():
            mats[k] = max(mats.get(k, 0), v)
        for k, v in b.items():
            cols[k] = max(cols.get(k, 0), v)
    scene.frame_set(now); out = {}
    for k, px in mats.items():
        m = bpy.data.materials.get(k)
        if m and m.get("library") and m.get("tile"):
            want = library.step(px * m["tile"], most); maps, _, took = library.texture(m["library"], want)
            for n in m.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.name in maps:
                    n.image = picture(maps[n.name], n.name == "color")
            m["res"] = took; out[m["library"]] = took
    for c, px in cols.items():
        name = c["library"]; r = library.info(name); tall = px * 2 * c.get("reach", 1)
        if c.get("lods"):
            lods = {int(k): v for k, v in json.loads(c["lods"]).items()}; want = 0 if tall > 420 else 1 if tall > 130 else 2; lod = min(lods, key=lambda x: (abs(x - want), x))
            if lod != c["lod"]:
                new = _link(library.model(name)[0], "objects", [lods[lod]]); [c.objects.unlink(o) for o in list(c.objects)]; [c.objects.link(o) for o in new]; c["lod"] = lod
        if r["from"] == "Poly Haven":
            want = library.step(px / max(density(c), 1e-6), most); path, took = library.model(name, want); base = os.path.dirname(path)
            for im in {n.image for o in c.all_objects if o.type == "MESH" for s in o.data.materials if s and s.node_tree for n in s.node_tree.nodes if n.type == "TEX_IMAGE" and n.image}:
                f = re.sub(r"_\d+k(?=\.\w+$)", f"_{took}", os.path.basename(bpy.path.abspath(im.filepath, library=im.library))); f = os.path.join(base, "textures", f)
                if os.path.exists(f):
                    im.filepath = f; im.reload()
            out[c.name[4:]] = f"{took}, detail {c.get('lod', 0)}"
        else:
            out[c.name[4:]] = "as it is"
    w = scene.world
    if w and w.node_tree and w.node_tree.get("library"):
        name = w.node_tree["library"]; r = scene.render; deg = math.degrees(2 * math.atan(max(r.resolution_x, r.resolution_y) / 2 / lens(scene))); want = library.step(360 / deg * max(r.resolution_x, r.resolution_y), most) if empty > .02 else "2k"  # 8k at most: a 16k sky alone takes 2 GB on the graphics card
        path, took = library.sky(name, want); n = w.node_tree.nodes["sky"]; n.image = picture(path, False); n.image.colorspace_settings.name = "Linear Rec.709"; out[name] = took + ("" if empty > .02 else " (light only)")
    return out


def listing(files):
    """What .blend libraries without an index of their own offer: things marked as assets, by kind."""
    out = {}
    for f in files:
        try:
            with bpy.data.libraries.load(f, link=True, assets_only=True) as (src, _):
                out[f] = {k: list(getattr(src, k)) for k in ("collections", "objects", "materials", "node_groups", "worlds") if getattr(src, k)}
        except (OSError, RuntimeError) as e:
            out[f] = {}; print("not readable:", f, e)
    return out


def shelves_in_blender():
    return [l.path for l in bpy.context.preferences.filepaths.asset_libraries if l.path]
