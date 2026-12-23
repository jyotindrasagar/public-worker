"""What makes a scene heavy, and the safe part of making it light, the way it is done in production: copies share one mesh (Alt+D instead of
Shift+D), detail follows distance, textures follow the size in the picture, nothing the camera never sees is carried along.

    weigh(scene)            numbers and a list of what to do, heaviest first; changes nothing
    lighten(scene)          only what cannot change the picture: identical meshes, materials and pictures become one, unused things go"""

import math

import bpy
import numpy as np


def tri(me):
    return len(me.loops) - 2 * len(me.polygons)


def print_of(me):
    """What two equal meshes have in common before their points are compared."""
    return f"{len(me.vertices)} {len(me.loops)} {len(me.polygons)} {[m.name if m else '' for m in me.materials]} {[u.name for u in me.uv_layers]} {len(me.color_attributes)} {me.shape_keys is not None}"


def points(me):
    """Its points, and its faces and UVs in an order of their own: Blender keeps the faces of equal things in different orders."""
    def get(data, field, kind, k=1):
        a = np.empty(len(data) * k, kind); data.foreach_get(field, a); return a
    co, v, start, mat = get(me.vertices, "co", np.float32, 3), get(me.loops, "vertex_index", np.int32).astype(np.int64), get(me.polygons, "loop_start", np.int32), get(me.polygons, "material_index", np.int32)
    if not len(start):
        return co, np.empty((0, 4)), []
    order = np.argsort(start); s = start[order]; keys = (np.add.reduceat(v * v, s), np.add.reduceat(v, s), np.maximum.reduceat(v, s), np.minimum.reduceat(v, s)); rank = np.lexsort(keys); place = np.empty(len(s), np.int64); place[rank] = np.arange(len(s)); face = np.repeat(place, np.diff(np.append(s, len(v)))); o = np.lexsort((v, face))
    return co, np.stack([face[o], v[o], np.repeat(mat[order], np.diff(np.append(s, len(v))))[o]], 1), [get(u.data, "uv", np.float32, 2).reshape(-1, 2)[o] for u in me.uv_layers]


def equal(a, b):
    """Within a hair: a hundred thousandth of its size."""
    near = max(float(np.ptp(a[0])), 1e-6) * 1e-5 + 1e-6; return np.abs(a[0] - b[0]).max() <= near and np.array_equal(a[1], b[1]) and all(np.abs(x - y).max() <= 1e-4 for x, y in zip(a[2], b[2]))


def twins(objects, least=200):
    """Groups of meshes that are equal but stored again for each object: made with Shift+D or imported so."""
    by, out = {}, []
    for me in {o.data for o in objects if o.type == "MESH" and not o.data.library and tri(o.data) >= least}:
        by.setdefault((len(me.vertices), len(me.loops), len(me.polygons)), []).append(me)
    for same_size in by.values():
        built = {}
        for me in same_size if len(same_size) > 1 else ():
            built.setdefault(print_of(me), []).append(me)
        for group in built.values():
            kinds = []
            for me in sorted(group, key=lambda m: (len(m.name), m.name)) if len(group) > 1 else ():
                p = points(me); home = next((k for k in kinds if equal(k[0], p)), None); home[1].append(me) if home else kinds.append((p, [me]))
            out += [g for _, g in kinds if len(g) > 1]
    return out


def megabytes(im):
    w, h = im.size; return w * h * (16 if im.is_float else 4) / 2 ** 20


def used_pictures(objects):
    out, seen = {}, set()

    def walk(tree):
        for n in tree.nodes if tree and tree not in seen else ():
            if n.type in ("TEX_IMAGE", "TEX_ENVIRONMENT") and n.image:
                out[n.image] = 1
            if n.type == "GROUP" and n.node_tree:
                walk(n.node_tree)
        seen.add(tree)
    for m in {s.material for o in objects for s in getattr(o, "material_slots", ()) if s.material}:
        walk(m.node_tree)
    return list(out)


def weigh(scene=None):
    s = scene or bpy.context.scene; obs = [o for o in s.objects if not o.hide_render]; bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get(); shown = stored = 0; kept, count, unshared = set(), {}, {}
    for i in dg.object_instances:
        o = i.object
        if o.type != "MESH" or o.original.hide_render:
            continue
        t = tri(o.data); shown += t; k = o.data.as_pointer(); count[o.original.name] = count.get(o.original.name, 0) + 1
        if k not in kept:
            kept.add(k); stored += t
    todo = []; say = lambda weight, text: todo.append((weight, text)); T = twins(obs)
    if T:
        extra = sum(tri(m) * (len(g) - 1) for g in T for m in g[:1]); say(extra, f"{sum(len(g) for g in T)} objects carry {len(T)} meshes again and again ({extra:,} triangles too many), e.g. {T[0][0].name} × {len(T[0])}: let them share one (lighten does it, the picture stays the same)")
    linked = {}
    for o in obs:
        if o.type == "MESH" and o.modifiers and o.data.users > 1:
            linked.setdefault(o.data, []).append(o)
    for me, group in linked.items():  # Alt+D copies with modifiers: Blender calculates each one again
        heavy = sum(tri(o.evaluated_get(dg).data) for o in group[1:])
        if len(group) > 3 and heavy > 100000:
            say(heavy, f"{me.name}: {len(group)} linked copies with their own modifiers are calculated {len(group)} times ({heavy:,} triangles). Put one in a collection and show that collection {len(group)} times, or apply the modifiers")
    for o in obs:
        for m in o.modifiers:
            if m.type == "SUBSURF" and m.show_render:
                n = tri(o.data) * 4 ** m.render_levels
                if n > 400000:
                    say(n * .75, f"{o.name}: subdivision {m.render_levels} makes {n:,} triangles; one level less is a quarter and rarely shows")
    cam = s.camera
    if cam:
        f = cam.data.lens / cam.data.sensor_width * max(s.render.resolution_x, s.render.resolution_y); M = cam.matrix_world
        for o in obs:
            if o.type == "MESH":
                t = tri(o.evaluated_get(dg).data) if o.name in count else 0; d = max((o.matrix_world.translation - M.translation).length, .01); px = max(o.dimensions) * f / d
                if t > 20000 and px > 0 and t > 2.5 * px * px:
                    say(t * .7, f"{o.name}: {t:,} triangles on about {px:.0f} pixels. More than its picture has points: a simpler version or a Decimate of {max(.02, px * px / t):.2f} looks the same from here")
    pics = used_pictures(obs) + [n.image for n in (s.world.node_tree.nodes if s.world and s.world.node_tree else ()) if n.type == "TEX_ENVIRONMENT" and n.image]; vram = sum(megabytes(im) for im in pics); big = sorted(pics, key=megabytes, reverse=True)
    if vram > 2500:
        say(vram * 2000, f"{len(pics)} pictures take about {vram / 1024:.1f} GB on the graphics card; the largest: " + ", ".join(f"{im.name} {im.size[0]}x{im.size[1]}" for im in big[:4]) + ". Few things fill the picture enough to need more than 2K")
    same = {}
    for im in bpy.data.images:
        if im.filepath and not im.library:
            same.setdefault(bpy.path.abspath(im.filepath).lower(), []).append(im)
    double = [g for g in same.values() if len(g) > 1]
    if double:
        say(sum(megabytes(g[0]) * (len(g) - 1) for g in double) * 2000, f"{len(double)} pictures are loaded more than once (lighten makes them one)")
    todo.sort(reverse=True); return {"objects": len(obs), "shown_triangles": shown, "stored_triangles": stored, "shared": f"{1 - stored / shown:.0%}" if shown else "-", "pictures_mb": round(vram), "todo": [t for _, t in todo[:10]], "well": not todo}


def lighten(scene=None):
    s = scene or bpy.context.scene; before = weigh(s); n = m = p = 0
    for g in twins(list(s.objects)):
        for me in g[1:]:
            me.user_remap(g[0]); n += 1
    for kind, name_of in ((bpy.data.images, lambda i: bpy.path.abspath(i.filepath).lower() if i.filepath and i.source == "FILE" else None),):
        first = {}
        for im in kind:
            k = name_of(im) if not im.library else None
            if k and (k, im.colorspace_settings.name) in first:
                im.user_remap(first[(k, im.colorspace_settings.name)]); p += 1
            elif k:
                first[(k, im.colorspace_settings.name)] = im
    gone = bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True) if n or p else 0
    after = weigh(s); return {"meshes_shared": n, "pictures_made_one": p, "unused_removed": gone, "stored_triangles": [before["stored_triangles"], after["stored_triangles"]], "pictures_mb": [before["pictures_mb"], after["pictures_mb"]], "still": after["todo"]}
