"""Pictures, textures and export for models made with kit.py. Always runs in a Blender without a window, on a copy."""

import math
import os

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

import ageing
import kit


# ---------- pictures ----------
def studio(lo, hi):
    """A plain grey studio around the model, in a scene of its own."""
    s = bpy.data.scenes.new("Kit studio"); c, r = (lo + hi) / 2, max((hi - lo).length / 2, .001); w = bpy.data.worlds.new("Kit studio"); s.world = w; w.use_nodes = True; b = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND"); b.inputs[0].default_value = (.62, .65, .7, 1); b.inputs[1].default_value = .55
    for (x, y, z), e, size in (((-1.6, -2.2, 2.4), 95, 1.6), ((2.4, -1.2, 1.2), 38, 2.4), ((.6, 2.6, 2.2), 70, 1.2)):
        l = bpy.data.lights.new("k", "AREA"); l.energy, l.size = e * r * r, size * r; o = bpy.data.objects.new("k", l); s.collection.objects.link(o); o.location = c + Vector((x, y, z)) * r; o.rotation_euler = (c - o.location).to_track_quat("-Z", "Y").to_euler()
    me = bpy.data.meshes.new("floor"); g = 40 * r; me.from_pydata([(c.x - g, c.y - g, lo.z - r * .001), (c.x + g, c.y - g, lo.z - r * .001), (c.x + g, c.y + g, lo.z - r * .001), (c.x - g, c.y + g, lo.z - r * .001)], [], [(0, 1, 2, 3)]); m = bpy.data.materials.new("floor"); m.use_nodes = True
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"); p.inputs["Base Color"].default_value = (.36, .37, .39, 1); p.inputs["Roughness"].default_value = .9; me.materials.append(m); f = bpy.data.objects.new("floor", me); s.collection.objects.link(f)
    s.render.engine = "BLENDER_EEVEE"; s.view_settings.view_transform = "AgX"; s.render.image_settings.file_format = "PNG"; s.render.film_transparent = False
    for k, v in (("taa_render_samples", 24), ("use_raytracing", True)):
        if hasattr(s.eevee, k):
            setattr(s.eevee, k, v)
    return s, c, r, f


VIEWS = {"corner": (-35, 62), "front": (0, 90), "right": (90, 90), "back": (180, 90), "left": (-90, 90), "top": (0, 0.01), "low": (28, 97), "behind": (145, 62)}


def sheet(name, path, views=("corner", "front", "right", "top"), wire=False, size=560, zoom=None, clay=False):
    """The model from several sides in one picture (reading order as in views). zoom: name of a part to fill the frame with. clay: all in one matt grey, to judge the shape."""
    obs = kit.visible(name); tmp = []
    import shots  # here, because it needs this file itself
    for o in obs:
        tmp.append((o.name, kit.stand_in(o)))
    if not tmp:
        raise kit.Bad("nothing to look at")
    aim = [n for k, n in tmp if not zoom or k == zoom or k.startswith(zoom)]
    if not aim:
        raise kit.Bad(f"no part called {zoom}")
    first = {o.name: o for o in obs}; lo, hi = shots.bounds([first[k] for k, n in tmp if n in aim]); flo = shots.bounds(obs)[0].z; s, c, r, floor = studio(Vector((lo.x, lo.y, flo)) if not zoom else lo, hi); c = (lo + hi) / 2; r = (hi - lo).length / 2
    if zoom:
        floor.location.z = flo - lo.z
    plain, clay = clay and not wire, None
    if wire or plain:
        clay, line = bpy.data.materials.new("clay"), bpy.data.materials.new("line"); clay.use_nodes = line.use_nodes = True; clay.node_tree.nodes[0].inputs[0].default_value = (.75, .75, .75, 1); 
        for n in line.node_tree.nodes:
            if n.type == "BSDF_PRINCIPLED":
                n.inputs["Base Color"].default_value = (.01, .03, .08, 1)
        for n in clay.node_tree.nodes:
            if n.type == "BSDF_PRINCIPLED":
                n.inputs["Base Color"].default_value = (.7, .7, .7, 1); n.inputs["Roughness"].default_value = .8
    for _, n in tmp:
        s.collection.objects.link(n)
        if kit.light(n):  # shared by all its copies: left as it is
            continue
        if plain:
            n.data.materials.clear(); n.data.materials.append(clay)
        if wire:
            n.data.materials.clear(); n.data.materials.append(clay); n.data.materials.append(line); m = n.modifiers.new("w", "WIREFRAME"); m.thickness, m.use_replace, m.material_offset, m.use_even_offset, m.offset = r * .0028, False, 1, False, 1
    if not clay and any(ageing.aged(n) for _, n in tmp if n.type == "MESH"):  # the quick engine cannot see edges and corners
        cycles(s, 40); s.cycles.use_denoising = True; s.render.use_persistent_data = bpy.app.version != (5, 3, 0)
    cam = bpy.data.cameras.new("k"); cam.lens = 70; cam.clip_start, cam.clip_end = r * .01, r * 200; co = bpy.data.objects.new("k", cam); s.collection.objects.link(co); s.camera = co; s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = size, int(size * .8), 100; pics = []
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    for v in views:
        if v not in VIEWS:
            raise kit.Bad(f"views are {' '.join(VIEWS)}")
        az, pol = (math.radians(a) for a in VIEWS[v]); d = Vector((math.sin(az) * math.sin(pol), -math.cos(az) * math.sin(pol), math.cos(pol))); q = (-d).to_track_quat("-Z", "Y"); co.rotation_euler = q.to_euler(); inv = q.to_matrix().transposed(); P = [inv @ (p - c) for p in corners]; tx, ty = 18 / 70 * .9, 18 / 70 * .8 * .88
        co.location = c + d * max(max(abs(p.x) / tx + p.z, abs(p.y) / ty + p.z) for p in P)
        if co.location.z < floor.location.z + lo.z + r * .06 and d.z <= 0:  # never from under the floor
            co.location.z = floor.location.z + lo.z + r * .06; co.rotation_euler = (c - co.location).to_track_quat("-Z", "Y").to_euler()
        s.render.filepath = os.path.join(os.path.dirname(path), f"_{v}.png"); bpy.ops.render.render(write_still=True, scene=s.name)
        im = bpy.data.images.load(s.render.filepath); a = np.empty(len(im.pixels), np.float32); im.pixels.foreach_get(a); pics.append(a.reshape(im.size[1], im.size[0], 4)); os.remove(s.render.filepath)
    cols = 2 if len(pics) > 1 else 1; rows = math.ceil(len(pics) / cols); h, w = pics[0].shape[:2]; big = np.ones((rows * h, cols * w, 4), np.float32)
    for i, a in enumerate(pics):
        y, x = rows - 1 - i // cols, i % cols; big[y * h:(y + 1) * h, x * w:(x + 1) * w] = a
    write(big, path); return {"picture": path, "views": list(views)}


def write(a, path, colour=True):
    im = bpy.data.images.new("kit out", a.shape[1], a.shape[0], alpha=True); im.colorspace_settings.name = "sRGB" if colour else "Non-Color"; im.pixels.foreach_set(np.clip(a, 0, 1).astype(np.float32).ravel()); im.file_format = "JPEG" if path.lower().endswith(".jpg") else "PNG"; im.filepath_raw = path; os.makedirs(os.path.dirname(path), exist_ok=True); im.save(); bpy.data.images.remove(im)


# ---------- finished copies ----------
def solid(name, join=True):
    """Finished mesh copies with every step applied, ready to unwrap: one object, or one per part."""
    root = next(o for o in bpy.data.collections[name].objects if o.get("kit root")); inv = root.matrix_world.inverted(); own_files = [o for o in kit.visible(name) if o.instance_collection]; many = [o for o in kit.visible(name) if o.get("kit copies")]
    if own_files:
        raise kit.Bad(f"{', '.join(o.name for o in own_files[:4])}: library things keep their own files and textures. Give the other app those (studio_library, get) and export the rest: hide them first")
    for o in many:  # only here copies become mesh
        n, t = kit.copies(o)
        if t > 3_000_000:
            raise kit.Bad(f"{o.name} would become {t:,} triangles. Export one of the things and scatter it in the other app, or use fewer")
        kit.knob(o.modifiers["Scatter"], "Real", True)
    bpy.context.view_layer.update(); out = [bpy.data.objects.new(o.name, kit.evaluated_in(o, inv)) for o in kit.visible(name)]  # measured here: another scene does not know these parts
    s = bpy.data.scenes.new("Kit export"); bpy.context.window.scene = s
    for n in out:
        s.collection.objects.link(n)
    bpy.context.view_layer.update()
    for o in bpy.context.view_layer.objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = out[0]
    if join and len(out) > 1:
        bpy.ops.object.join(); out = [bpy.context.view_layer.objects.active]
    if join:
        out[0].name = out[0].data.name = "SM_" + safe(name)
    return s, out


def safe(n):
    return "".join(c if c.isalnum() else "_" for c in n).strip("_")


def unwrap(o, margin=.01):
    """margin .01 leaves 10 to 20 pixels between pieces at 2K: enough that colours do not run into each other in the distance."""
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
    while o.data.uv_layers:
        o.data.uv_layers.remove(o.data.uv_layers[0])
    o.data.uv_layers.new(name="UVMap"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0, correct_aspect=True, scale_to_bounds=False); bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.average_islands_scale(); bpy.ops.uv.pack_islands(rotate=True, margin=margin); bpy.ops.object.mode_set(mode="OBJECT")


def uv_facts(o, res):
    """Coverage, overlap and sharpness of the unwrap, by drawing it."""
    me = o.data; me.calc_loop_triangles(); uv = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2); t = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("loops", t); T = uv[t].reshape(-1, 3, 2)
    a2 = np.abs((T[:, 1, 0] - T[:, 0, 0]) * (T[:, 2, 1] - T[:, 0, 1]) - (T[:, 2, 0] - T[:, 0, 0]) * (T[:, 1, 1] - T[:, 0, 1])) / 2; ar = np.empty(len(me.loop_triangles), np.float32); me.loop_triangles.foreach_get("area", ar); n = 512; g = np.zeros((n, n), np.int16)
    for q in T * n:
        x0, y0 = np.floor(q.min(0)).astype(int).clip(0, n - 1); x1, y1 = np.ceil(q.max(0)).astype(int).clip(0, n); X, Y = np.meshgrid(np.arange(x0, max(x1, x0 + 1)) + .5, np.arange(y0, max(y1, y0 + 1)) + .5); e = [(q[(i + 1) % 3, 0] - q[i, 0]) * (Y - q[i, 1]) - (q[(i + 1) % 3, 1] - q[i, 1]) * (X - q[i, 0]) for i in range(3)]
        m = ((e[0] > 1e-4) & (e[1] > 1e-4) & (e[2] > 1e-4)) | ((e[0] < -1e-4) & (e[1] < -1e-4) & (e[2] < -1e-4)); g[y0:y0 + m.shape[0], x0:x0 + m.shape[1]] += m
    return {"used": round(float((g > 0).mean()), 2), "overlap": round(float((g > 1).sum() / max(1, (g > 0).sum())), 3), "outside": int(((uv < -1e-4) | (uv > 1.0001)).sum()), "pixels_per_cm": round(float(np.sqrt(a2.sum() / max(ar.sum(), 1e-12)) * res / 100), 1)}


# ---------- baking ----------
def cycles(s, samples):
    import addon_utils
    addon_utils.enable("cycles"); s.render.engine = "CYCLES"; s.cycles.samples = samples; s.cycles.use_denoising = False
    try:
        p = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                p.compute_device_type = kind; p.get_devices()
            except TypeError:
                continue
            if any(d.type == kind for d in p.devices):
                for d in p.devices:
                    d.use = d.type == kind
                s.cycles.device = "GPU"; return kind
    except Exception:
        pass
    return "CPU"


def bake(s, o, res, folder, base):
    """Colour, normal, and occlusion/roughness/metal packed into one picture, the way Unreal wants them."""
    fine = any(m.get("kit aged") for m in o.data.materials if m); dev = cycles(s, 64 if fine else 1); s.render.bake.margin = max(4, res // 128); s.render.bake.use_selected_to_active = False; mats = [m for m in o.data.materials if m]; got = {}

    def target(im):
        for m in mats:
            n = m.node_tree.nodes.get("kit bake") or m.node_tree.nodes.new("ShaderNodeTexImage"); n.name = "kit bake"; n.image = im; m.node_tree.nodes.active = n
            for x in m.node_tree.nodes:
                x.select = x == n

    def image(name, colour):
        im = bpy.data.images.new(name, res, res, float_buffer=not colour); im.colorspace_settings.name = "sRGB" if colour else "Non-Color"; return im

    def arr(im):
        a = np.empty(res * res * 4, np.float32); im.pixels.foreach_get(a); return a.reshape(res, res, 4)

    def channel(sock, colour):  # shows one input of every material as plain light and bakes that: exact, no lighting in it
        undo = []
        for m in mats:
            T = m.node_tree; p = next(n for n in T.nodes if n.type == "BSDF_PRINCIPLED"); out = next(n for n in T.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output); old = out.inputs["Surface"].links[0].from_socket; e = T.nodes.new("ShaderNodeEmission"); i = p.inputs[sock]
            if i.is_linked:
                T.links.new(i.links[0].from_socket, e.inputs[0])
            else:
                v = i.default_value; e.inputs[0].default_value = v if hasattr(v, "__len__") else (v, v, v, 1)
            T.links.new(e.outputs[0], out.inputs["Surface"]); undo.append((T, e, old, out))
        im = image(sock, colour); target(im); bpy.ops.object.bake(type="EMIT"); a = arr(im)
        for T, e, old, out in undo:
            T.links.new(old, out.inputs["Surface"]); T.nodes.remove(e)
        return a, im
    bc, im = channel("Base Color", True); got["BC"] = os.path.join(folder, f"T_{base}_BC.png"); bc[..., 3] = 1; write(bc, got["BC"])
    r, _ = channel("Roughness", False); m, _ = channel("Metallic", False); em = any(next(n for n in x.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Emission Strength"].default_value > 0 for x in mats)
    if em:
        for x in mats:  # colour times strength, scaled into 0-1
            p = next(n for n in x.node_tree.nodes if n.type == "BSDF_PRINCIPLED"); k = min(1, p.inputs["Emission Strength"].default_value); c = p.inputs["Emission Color"].default_value; p.inputs["Emission Color"].default_value = (*[v * k for v in c[:3]], 1)
        e, _ = channel("Emission Color", True); e[..., 3] = 1; got["E"] = os.path.join(folder, f"T_{base}_E.png"); write(e, got["E"])
    s.cycles.samples = 64 if fine else 16; n = image("n", False); target(n); bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT"); N = arr(n); N[..., 3] = 1; got["N"] = os.path.join(folder, f"T_{base}_N.png"); write(N, got["N"], False)
    D = N.copy(); D[..., 1] = 1 - D[..., 1]; got["N_unreal"] = os.path.join(folder, f"T_{base}_N_DirectX.png"); write(D, got["N_unreal"], False)
    lo, hi = kit.box_of(v.co for v in o.data.vertices); w = bpy.data.worlds.new("Kit bake"); s.world = w; w.light_settings.distance = (hi - lo).length * .2  # corners and gaps, not the far side of the thing
    s.cycles.samples = 128; ao = image("ao", False); target(ao); bpy.ops.object.bake(type="AO"); A = arr(ao); orm = np.dstack([A[..., 0], r[..., 0], m[..., 0], np.ones((res, res), np.float32)]); got["ORM"] = os.path.join(folder, f"T_{base}_ORM.png"); write(orm, got["ORM"], False)
    return got, dev, em


def baked_material(name, t, glow):
    m = bpy.data.materials.new("M_" + name); m.use_nodes = True; T = m.node_tree; p = next(n for n in T.nodes if n.type == "BSDF_PRINCIPLED")

    def img(f, colour, y):
        n = T.nodes.new("ShaderNodeTexImage"); n.image = bpy.data.images.load(f); n.location = (-600, y)
        if not colour:
            n.image.colorspace_settings.name = "Non-Color"
        return n
    a, o, n = img(t["BC"], True, 300), img(t["ORM"], False, 0), img(t["N"], False, -300); sp = T.nodes.new("ShaderNodeSeparateColor"); sp.location = (-300, 0); nm = T.nodes.new("ShaderNodeNormalMap"); nm.location = (-300, -300); L = T.links
    L.new(a.outputs[0], p.inputs["Base Color"]); L.new(o.outputs[0], sp.inputs[0]); L.new(sp.outputs[1], p.inputs["Roughness"]); L.new(sp.outputs[2], p.inputs["Metallic"]); L.new(n.outputs[0], nm.inputs["Color"]); L.new(nm.outputs[0], p.inputs["Normal"])
    if glow:
        e = img(t["E"], True, -600); L.new(e.outputs[0], p.inputs["Emission Color"]); p.inputs["Emission Strength"].default_value = 1
    from io_scene_gltf2.blender.com.material_helpers import create_settings_group, get_gltf_node_name  # how the glTF exporter finds occlusion
    g = bpy.data.node_groups.get(get_gltf_node_name()) or create_settings_group(get_gltf_node_name())
    gn = T.nodes.new("ShaderNodeGroup"); gn.node_tree = g; L.new(sp.outputs[0], gn.inputs["Occlusion"]); return m


# ---------- export ----------
def export(name, folder, res=2048, lods=0, collision="hull", join=True, textures=True):
    """glb and fbx with baked textures, in metres (Unreal reads them at the right size), standing on the origin."""
    os.makedirs(folder, exist_ok=True); s, obs = solid(name, join); base, facts, files = safe(name), {}, {}
    if textures and not join:
        raise kit.Bad("textures are baked onto one object: use join, or textures=false")
    if textures:
        o = obs[0]; unwrap(o); facts["uv"] = uv_facts(o, res); t, dev, glow = bake(s, o, res, folder, base); facts["baked_on"] = dev; files["textures"] = sorted(os.path.basename(x) for x in t.values()); m = baked_material(base, t, glow); o.data.materials.clear(); o.data.materials.append(m)
        o.data.polygons.foreach_set("material_index", [0] * len(o.data.polygons)); o.data.update()
    tris = lambda o: sum(len(p.vertices) - 2 for p in o.data.polygons); facts["tris"] = sum(tris(o) for o in obs); bpy.ops.object.select_all(action="DESELECT")
    for o in obs:
        o.select_set(True)
    glb = os.path.join(folder, f"SM_{base}.glb"); bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", use_selection=True, use_active_scene=True, export_apply=True, export_yup=True, export_tangents=bool(textures)); files["glb"] = glb; extra = []
    if lods and join:
        facts["lods"] = [facts["tris"]]; g = bpy.data.objects.new(f"SM_{base}_LODs", None); g["fbx_type"] = "LodGroup"; s.collection.objects.link(g); extra.append(g); obs[0].parent = g; obs[0].name = f"SM_{base}_LOD0"
        for i in range(1, lods + 1):
            c = obs[0].copy(); c.data = obs[0].data.copy(); c.name = f"SM_{base}_LOD{i}"; s.collection.objects.link(c); d = c.modifiers.new("d", "DECIMATE"); d.ratio = .5 ** i; bpy.context.view_layer.update(); me = bpy.data.meshes.new_from_object(c.evaluated_get(bpy.context.evaluated_depsgraph_get())); c.modifiers.clear(); c.data = me; extra.append(c); facts["lods"].append(tris(c))
    if collision == "hull":  # Unreal attaches it by name; with LODs that is the name of the LOD group, not of LOD0
        for o in obs:
            c = o.copy(); c.data = o.data.copy(); c.parent = None; bm = bmesh.new(); bm.from_mesh(c.data); r = bmesh.ops.convex_hull(bm, input=bm.verts); bmesh.ops.delete(bm, geom=[x for x in r["geom_interior"] + r["geom_unused"] if isinstance(x, bmesh.types.BMVert)], context="VERTS"); hull = {x for x in r["geom"] if isinstance(x, bmesh.types.BMFace)}; bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in hull], context="FACES")
            bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(8), verts=bm.verts, edges=bm.edges); bmesh.ops.triangulate(bm, faces=bm.faces); bm.to_mesh(c.data); bm.free(); c.data.materials.clear(); c.name = "UCX_" + (f"SM_{base}_LODs" if lods and join else o.name if o.name.startswith("SM_") else "SM_" + o.name) + "_00"; s.collection.objects.link(c); extra.append(c); facts["collision_tris"] = facts.get("collision_tris", 0) + tris(c)
    for o in extra:
        o.select_set(True)
    fbx = os.path.join(folder, f"SM_{base}.fbx"); bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, object_types={"MESH", "EMPTY"}, mesh_smooth_type="FACE", use_tspace=bool(textures), axis_forward="-Z", axis_up="Y", apply_unit_scale=True, apply_scale_options="FBX_SCALE_NONE", path_mode="RELATIVE", bake_anim=False, use_custom_props=True); files["fbx"] = fbx
    return {**facts, **files, "folder": folder}


def reread(path):
    """Opens an exported file in an empty scene and measures it: what the other program will get."""
    s = bpy.data.scenes.new("Kit reread"); bpy.context.window.scene = s; me = kit.load(path); lo, hi = kit.box_of(v.co for v in me.vertices); bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    return {"size_m": [round(x, 4) for x in hi - lo], "lowest_m": round(lo.z, 4), "tris": sum(len(p.vertices) - 2 for p in me.polygons), "open_edges": sum(e.is_boundary for e in bm.edges)}
