"""Claude Studio for Houdini: opens a private local door while Houdini runs. Nothing to click, no chat here."""

import atexit
import importlib.util
import json
import os
import time

import hou

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
door = DOOR = None


def _root():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)["root"]


def _node(path):
    n = hou.node(path)
    if not n:
        raise ValueError(f"No node {path}")
    return n


def _pane():
    p = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
    return p.pwd().path() if p else "/obj"


def _marks():
    try:
        return hou.anim.bookmarks()
    except AttributeError:
        return ()


def hello():
    new = hou.hipFile.isNewFile()
    return {"project": None if new else os.path.normpath(hou.hipFile.path()), "version": hou.applicationVersionString(), "license": str(hou.licenseCategory()).split(".")[-1], "saved": not hou.hipFile.hasUnsavedChanges(),
            "frame": hou.frame(), "fps": hou.fps(), "range": list(hou.playbar.frameRange()), "network": _pane(), "selected": [n.path() for n in hou.selectedNodes()][:20], "openMarkers": len(_marks())}


def _brief(n):
    r = {"path": n.path(), "type": n.type().name()}
    i = [x.path().rsplit("/", 1)[-1] for x in n.inputs() if x]
    if i:
        r["from"] = i
    for k, f in (("display", "isDisplayFlagSet"), ("render", "isRenderFlagSet"), ("bypass", "isBypassed")):
        try:
            if getattr(n, f)():
                r[k] = True
        except AttributeError:
            pass
    if n.errors():
        r["error"] = True
    return r


def nodes(path="", query="", deep=False, limit=150):
    top, q = _node(path or _pane()), query.lower()
    got = [n for n in (top.allSubChildren(recurse_in_locked_nodes=False) if deep else top.children()) if q in (n.path() + " " + n.type().name()).lower()]
    return {"network": top.path(), "total": len(got), "nodes": [_brief(n) for n in got[:limit]]}


def node(path, all=False):
    n = _node(path)
    r = {**_brief(n), "comment": n.comment(), "errors": list(n.errors()), "warnings": list(n.warnings()), "children": len(n.children()), "settings": {}}
    for p in n.parms():
        if len(r["settings"]) >= 150:
            break
        try:
            if not all and p.isAtDefault() and not p.keyframes():
                continue
            try:
                e = p.expression()
            except hou.OperationFailed:
                e = None
            r["settings"][p.name()] = {"value": p.eval(), "expression": e} if e else p.eval()
        except hou.Error:  # buttons and folders have no value
            continue
    try:
        g = n.geometry()
        if g:
            r["geometry"] = {"points": g.intrinsicValue("pointcount"), "primitives": g.intrinsicValue("primitivecount"), "attributes": [a.name() for a in g.pointAttribs()] + ["prim:" + a.name() for a in g.primAttribs()]}
    except (AttributeError, hou.Error):
        pass
    return r


def errors(path="/obj"):
    return [{"path": n.path(), "errors": list(n.errors()), "warnings": list(n.warnings())} for n in _node(path).allSubChildren(recurse_in_locked_nodes=False) if n.errors() or n.warnings()][:60]


def markers():
    return [{"name": b.name(), "frame": b.startFrame(), "end_frame": b.endFrame(), "at": hou.frameToTime(b.startFrame())} for b in _marks()]


def look(frame=None, size=1200):
    v = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer)
    if not v:
        raise ValueError("No scene view is open")
    path = os.path.join(_root(), "logs", "studio", "looks", f"houdini-{int(time.time() * 1000)}.png").replace("\\", "/")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s, f, (w, h) = v.flipbookSettings().stash(), hou.frame() if frame is None else frame, v.curViewport().size()[2:4]
    k = min(1, size / max(w, h, 1))
    s.frameRange((f, f))
    s.output(path)
    s.outputToMPlay(False)
    s.useResolution(True)
    s.resolution((max(64, int(w * k)), max(64, int(h * k))))
    v.flipbook(v.curViewport(), s)
    if not os.path.exists(path):
        raise ValueError("Houdini did not write the picture")
    return {"picture": os.path.normpath(path)}


def code(code, why=""):
    with hou.undos.group("Claude: " + (why or "script")[:50]):
        return DOOR.run_code(code, {"hou": hou})


COMMANDS = {
    "nodes": (nodes, "The nodes in a network (default: the one the user has open): type, inputs, flags.", {"path": "e.g. /obj/geo1", "query": "words in the path or type", "deep": "true: everything below", "limit": "number"}, []),
    "node": (node, "One node in full: settings that are not default, errors, geometry counts and attributes.", {"path": "", "all": "true: default settings too"}, ["path"]),
    "errors": (errors, "Every node with an error or warning.", {"path": "where to look, default /obj"}, []),
    "markers": (markers, "The timeline bookmarks. Read only.", {}, []),
    "look": (look, "Save a picture of the scene view, then open it with Read.", {"frame": "number", "size": "longest side in pixels"}, []),
    "code": (code, "Run Python (hou). The last line's value and prints come back. One undo step.", {"code": "", "why": ""}, ["code"]),
}


def start():
    global door, DOOR
    if door or not hou.isUIAvailable():
        return
    spec = importlib.util.spec_from_file_location("claude_studio_door", os.path.join(HERE, "door.py"))
    DOOR = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(DOOR)
    door = DOOR.Door("houdini", _root(), COMMANDS, hello).open()
    atexit.register(door.close)
    hou.ui.addEventLoopCallback(door.pump)
