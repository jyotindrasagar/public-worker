"""Claude Studio for Blender: opens a private local door while Blender runs. Nothing to click, no chat here."""

import atexit
import json
import os
import time

import bpy

from .door import Door, run_code

HERE, door = os.path.dirname(__file__), None


def _root():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)["root"]


def _view():
    """A timer has no window: borrow the first one, and its 3D view when there is one."""
    wins = bpy.context.window_manager.windows
    for w in wins:
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                return bpy.context.temp_override(window=w, screen=w.screen, area=a, region=next(r for r in a.regions if r.type == "WINDOW")), True
    return bpy.context.temp_override(window=wins[0]), False


def _scene():
    return bpy.context.window_manager.windows[0].scene


def _fps(s):
    return s.render.fps / s.render.fps_base


def hello():
    s, w = _scene(), bpy.context.window_manager.windows[0]
    o = w.view_layer.objects.active
    return {"project": bpy.data.filepath or None, "version": bpy.app.version_string, "saved": not bpy.data.is_dirty, "scene": s.name,
            "objects": len(s.objects), "frame": s.frame_current, "range": [s.frame_start, s.frame_end], "fps": _fps(s), "engine": s.render.engine,
            "active": o.name if o else None, "mode": o.mode if o else "OBJECT", "openMarkers": len(s.timeline_markers)}


def _obj(name):
    o = bpy.data.objects.get(name)
    if not o:
        raise ValueError(f"No object {name}")
    return o


def objects(query="", type="", limit=150):
    q, r = query.lower(), []
    for o in _scene().objects:
        if q in o.name.lower() and (not type or o.type == type.upper()):
            d = {"name": o.name, "type": o.type, "at": list(o.location), "size": list(o.dimensions)}
            if o.parent:
                d["parent"] = o.parent.name
            if o.hide_viewport or not o.visible_get(view_layer=bpy.context.window_manager.windows[0].view_layer):
                d["hidden"] = True
            r.append(d)
    return {"total": len(r), "objects": r[:limit]}


def object_(name):
    o = _obj(name)
    r = {"name": o.name, "type": o.type, "location": list(o.location), "rotation": list(o.rotation_euler), "scale": list(o.scale), "dimensions": list(o.dimensions),
         "parent": o.parent.name if o.parent else None, "collections": [c.name for c in o.users_collection],
         "modifiers": [{"name": m.name, "type": m.type, "on": m.show_viewport} for m in o.modifiers], "constraints": [c.type for c in o.constraints],
         "materials": [m.material.name if m.material else None for m in o.material_slots], "animated": bool(o.animation_data and (o.animation_data.action or o.animation_data.drivers))}
    if o.type == "MESH":
        r["mesh"] = {"vertices": len(o.data.vertices), "faces": len(o.data.polygons), "uv": [u.name for u in o.data.uv_layers], "shape_keys": len(o.data.shape_keys.key_blocks) if o.data.shape_keys else 0}
    return r


def markers():
    s = _scene()
    return [{"name": m.name, "frame": m.frame, "at": (m.frame - s.frame_start) / _fps(s), "camera": m.camera.name if m.camera else None} for m in sorted(s.timeline_markers, key=lambda m: m.frame)]


def look(camera=False, frame=None, size=1200):
    s, r = _scene(), _scene().render
    path = os.path.join(_root(), "logs", "studio", "looks", f"blender-{int(time.time() * 1000)}.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ctx, view = _view()
    if not view and not camera:
        raise ValueError("No 3D view is open; pass camera")
    if camera and not s.camera:
        raise ValueError("The scene has no camera")
    i, was, at = r.image_settings, (r.filepath, r.resolution_x, r.resolution_y, r.resolution_percentage), s.frame_current
    fmt = (getattr(i, "media_type", None), i.file_format, i.color_mode, i.color_depth)
    try:
        with ctx:
            a = bpy.context.area
            w, h = (r.resolution_x, r.resolution_y) if camera else (a.width, a.height)
            k = min(1, size / max(w, h))
            r.resolution_x, r.resolution_y, r.resolution_percentage, r.filepath = int(w * k), int(h * k), 100, path
            if fmt[0]:
                i.media_type = "IMAGE"
            i.file_format = "PNG"
            if frame is not None:
                s.frame_set(int(frame))
            bpy.ops.render.opengl(write_still=True, view_context=not camera)
    finally:
        r.filepath, r.resolution_x, r.resolution_y, r.resolution_percentage = was
        if fmt[0]:
            i.media_type = fmt[0]
        i.file_format, i.color_mode, i.color_depth = fmt[1:]
        if s.frame_current != at:
            s.frame_set(at)
    return {"picture": path}


def code(code, why=""):
    try:
        with _view()[0]:
            return run_code(code, {"bpy": bpy, "C": bpy.context, "D": bpy.data, "scene": _scene()})
    finally:
        with _view()[0]:  # looked up again: the script may have opened another file
            if bpy.context.mode == "OBJECT" and bpy.ops.ed.undo_push.poll():
                bpy.ops.ed.undo_push(message="Claude: " + (why or "script")[:50])


COMMANDS = {
    "objects": (objects, "The scene's objects: type, place, size, parent.", {"query": "words in the name", "type": "MESH, CURVE, LIGHT, CAMERA, EMPTY...", "limit": "number"}, []),
    "object": (object_, "One object in full: transform, modifiers, materials, mesh counts.", {"name": ""}, ["name"]),
    "markers": (markers, "The timeline markers with frame and seconds. Read only.", {}, []),
    "look": (look, "Save a picture of the 3D view as the user sees it, or through the camera, then open it with Read.", {"camera": "true: through the scene camera", "frame": "number", "size": "longest side in pixels"}, []),
    "code": (code, "Run Python (bpy, C, D, scene). The last line's value and prints come back. One undo step.", {"code": "", "why": ""}, ["code"]),
}


def _pump():
    if door:
        door.pump()
    return 0.05


def register():
    global door
    if bpy.app.background or door:
        return
    door = Door("blender", _root(), COMMANDS, hello).open()
    atexit.register(door.close)
    bpy.app.timers.register(_pump, first_interval=0.5, persistent=True)


def unregister():
    global door
    if door:
        bpy.app.timers.unregister(_pump)
        door.close()
        door = None
