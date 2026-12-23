"""Claude Studio for Cinema 4D: opens a private local door while Cinema 4D runs. Nothing to click, no chat here."""

import json
import os
import time

import c4d

HERE = os.path.dirname(__file__)
ID = 1000007  # Maxon's range for private plugins; this one is never distributed
door = None


def _root():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)["root"]


def _door_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("claude_studio_door", os.path.join(HERE, "door.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _doc():
    return c4d.documents.GetActiveDocument()


def _vec(v):
    return [v.x, v.y, v.z]


def _walk(o, depth=0):
    while o:
        yield o, depth
        yield from _walk(o.GetDown(), depth + 1)
        o = o.GetNext()


def _markers(d):
    m, r, fps = c4d.documents.GetFirstMarker(d), [], d.GetFps()
    while m:
        t, n = m[c4d.TLMARKER_TIME], m[c4d.TLMARKER_LENGTH]
        r.append({"name": m.GetName(), "at": t.Get(), "frame": t.GetFrame(fps), **({"end": t.Get() + n.Get()} if n and n.Get() > 0 else {})})
        m = m.GetNext()
    return sorted(r, key=lambda x: x["at"])


def hello():
    d = _doc()
    p, o, fps = d.GetDocumentPath(), d.GetActiveObject(), d.GetFps()
    return {"project": os.path.join(p, d.GetDocumentName()) if p else None, "version": c4d.GetC4DVersion(), "saved": not d.GetChanged(), "document": d.GetDocumentName(),
            "objects": sum(1 for _ in _walk(d.GetFirstObject())), "fps": fps, "frame": d.GetTime().GetFrame(fps), "range": [d.GetMinTime().GetFrame(fps), d.GetMaxTime().GetFrame(fps)],
            "active": o.GetName() if o else None, "openMarkers": len(_markers(d))}


def objects(query="", limit=150):
    q, r = query.lower(), []
    for o, n in _walk(_doc().GetFirstObject()):
        if q in o.GetName().lower():
            x = {"name": o.GetName(), "type": o.GetTypeName(), "depth": n, "at": _vec(o.GetMg().off)}
            if o.GetEditorMode() == c4d.MODE_OFF:
                x["hidden"] = True
            if not o.GetDeformMode():
                x["off"] = True
            r.append(x)
    return {"total": len(r), "objects": r[:limit]}


def object_(name):
    o = next((o for o, _ in _walk(_doc().GetFirstObject()) if o.GetName() == name), None)
    if not o:
        raise ValueError(f"No object {name}")
    r = {"name": name, "type": o.GetTypeName(), "position": _vec(o.GetRelPos()), "rotation": _vec(o.GetRelRot()), "scale": _vec(o.GetRelScale()), "size": _vec(o.GetRad() * 2),
         "parent": o.GetUp().GetName() if o.GetUp() else None, "children": [c.GetName() for c in o.GetChildren()], "animated_tracks": [t.GetName() for t in o.GetCTracks()],
         "tags": [{"type": t.GetTypeName(), "name": t.GetName()} for t in o.GetTags()], "settings": {}}
    if o.IsInstanceOf(c4d.Opoint):
        r["points"] = o.GetPointCount()
    for bc, pid, _ in o.GetDescription(c4d.DESCFLAGS_DESC_NONE):
        if len(r["settings"]) >= 80:
            break
        k = bc[c4d.DESC_IDENT]
        if not k or k.startswith(("ID_BASEOBJECT", "ID_BASELIST", "ID_LAYER")):
            continue
        try:
            v = o[pid]
        except Exception:  # some settings cannot be read from Python
            continue
        if isinstance(v, c4d.Vector):
            v = _vec(v)
        if isinstance(v, (bool, int, float, str, list)):
            r["settings"][k] = v
    return r


def markers():
    return _markers(_doc())


def look(size=1200):
    d = _doc()
    rd = d.GetActiveRenderData().GetData()
    w, h = rd[c4d.RDATA_XRES], rd[c4d.RDATA_YRES]
    k = min(1, size / max(w, h))
    w, h = int(w * k), int(h * k)
    for i, v in ((c4d.RDATA_XRES, w), (c4d.RDATA_YRES, h), (c4d.RDATA_RENDERENGINE, c4d.RDATA_RENDERENGINE_PREVIEWHARDWARE), (c4d.RDATA_FRAMESEQUENCE, c4d.RDATA_FRAMESEQUENCE_CURRENTFRAME), (c4d.RDATA_SAVEIMAGE, False), (c4d.RDATA_GLOBALSAVE, False)):
        rd[i] = v
    b = c4d.bitmaps.BaseBitmap()
    b.Init(w, h, 24)
    got = c4d.documents.RenderDocument(d, rd, b, c4d.RENDERFLAGS_EXTERNAL)
    if got != c4d.RENDERRESULT_OK:
        raise ValueError(f"Cinema 4D did not render the view ({got})")
    path = os.path.join(_root(), "logs", "studio", "looks", f"cinema4d-{int(time.time() * 1000)}.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if b.Save(path, c4d.FILTER_PNG) != c4d.IMAGERESULT_OK:
        raise ValueError("The picture was not saved")
    return {"picture": path}


def code(code, why=""):
    d = _doc()
    d.StartUndo()
    try:
        return DOOR.run_code(code, {"c4d": c4d, "doc": d, "op": d.GetActiveObject()})
    finally:
        d.EndUndo()
        c4d.EventAdd()


COMMANDS = {
    "objects": (objects, "The object tree, top to bottom with depth: type and place.", {"query": "words in the name", "limit": "number"}, []),
    "object": (object_, "One object in full: transform, tags, animated tracks and its settings by symbol name.", {"name": ""}, ["name"]),
    "markers": (markers, "The timeline markers with exact time. Read only.", {}, []),
    "look": (look, "Save a viewport-quality picture through the render view, then open it with Read.", {"size": "longest side in pixels"}, []),
    "code": (code, "Run Python (c4d, doc, op). The last line's value and prints come back. For undo, call doc.AddUndo(c4d.UNDOTYPE_NEWOBJ or UNDOTYPE_CHANGE, obj) in the script.", {"code": "", "why": ""}, ["code"]),
}


class Link(c4d.plugins.MessageData):
    def GetTimer(self):
        return 60  # milliseconds

    def CoreMessage(self, id, bc):
        global door
        if id == c4d.MSG_TIMER:  # never ticks in the command-line tools, so only the real app opens a door
            if not door:
                door = DOOR.Door("cinema4d", _root(), COMMANDS, hello).open()
            door.pump()
        return True


def PluginMessage(id, data):
    global door
    if id == c4d.C4DPL_ENDACTIVITY and door:
        door.close()
        door = None
    return False


if __name__ == "__main__":
    DOOR = _door_module()
    c4d.plugins.RegisterMessagePlugin(id=ID, str="Claude Studio", info=0, dat=Link())
