"""Every node of the installed Blender, read from Blender itself: sockets, options and what it does.

    blender -b --factory-startup -P nodes.py -- out.json      write the index (a few seconds, once per Blender version)
    python nodes.py find out.json "scatter points on faces"   the closest nodes, one line each
    python nodes.py show out.json GeometryNodeInstanceOnPoints
"""
import json
import re
import sys

TREES = {"GeometryNodeTree": "geometry", "ShaderNodeTree": "shader", "CompositorNodeTree": "compositor"}


def dump(out):
    import bpy
    rows, seen = {}, set()
    names = sorted({n for n in dir(bpy.types) if re.match(r"(GeometryNode|ShaderNode|FunctionNode|CompositorNode|TextureNode|NodeEnable|NodeJoin|NodeClosure|NodeEvaluate|NodeCombine|NodeSeparate)", n)})
    for tree, kind in TREES.items():
        t = bpy.data.node_groups.new("index", tree)
        for n in names:
            try:
                x = t.nodes.new(n)
            except (RuntimeError, TypeError):
                continue
            row = rows.setdefault(n, {"name": x.bl_label, "in": [], "out": [], "opt": {}, "for": [], "about": ""}); row["for"].append(kind)
            if n in seen:
                t.nodes.remove(x); continue
            seen.add(n); r = x.bl_rna; row["about"] = (r.description or "").strip()

            def sock(s):
                d = getattr(s, "default_value", None); d = [round(v, 4) for v in d] if hasattr(d, "__len__") and not isinstance(d, str) else round(d, 4) if isinstance(d, float) else d if isinstance(d, (int, str, bool)) else None
                return [s.name, s.type.lower(), d, s.identifier, bool(s.enabled)]
            row["in"], row["out"] = [sock(s) for s in x.inputs], [sock(s) for s in x.outputs]; base = {p.identifier for p in bpy.types.Node.bl_rna.properties}
            for p in r.properties:
                if p.identifier not in base and not p.is_readonly:
                    row["opt"][p.identifier] = [i.identifier for i in p.enum_items] if p.type == "ENUM" else p.type.lower()
            t.nodes.remove(x)
        bpy.data.node_groups.remove(t)
    json.dump({"blender": bpy.app.version_string, "nodes": rows}, open(out, "w", encoding="utf-8")); print("INDEX", len(rows))


def line(k, r):
    s = lambda v: ", ".join(dict.fromkeys(x[0] or x[1] for x in v if x[4]))
    return f"{k} ({r['name']}; {'/'.join(r['for'])}): {r['about'][:140]} IN {s(r['in'])} OUT {s(r['out'])}"


SAME = {"scatter": "distribute", "copy": "instance", "copies": "instance", "duplicate": "instance", "random": "noise", "merge": "join", "combine": "join", "move": "position", "bevel": "round", "displace": "displacement", "mix": "blend"}


def find(d, q, n=8):
    """Whole words count most, words that only begin alike count less, parts inside a word not at all ("face" is not in "subsurface")."""
    stem = lambda t: {w if w.endswith("ss") else w.rstrip("s") for w in re.findall(r"[a-z0-9]+", t.lower())}
    ws, out = [w for w in stem(q) if len(w) > 1 and w not in ("on", "the", "to", "of", "and", "with", "node", "for", "in", "a")], []

    def hit(w, words):
        return max((1 if x == w else .4 if len(w) > 3 and x.startswith(w) else 0 for x in words), default=0)
    for k, r in d["nodes"].items():
        name, text = stem(r["name"] + " " + re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k)), stem(r["about"] + " " + " ".join(x[0] or "" for x in r["in"] + r["out"]))
        s = sum(max(3 * hit(v, name) + hit(v, text) for v in {w, SAME.get(w, w)}) for w in ws)
        if s:
            out.append((-s, len(name), k))
    return [line(k, d["nodes"][k]) for _, _, k in sorted(out)[:n]]


if __name__ == "__main__":
    if "--" in sys.argv:
        dump(sys.argv[sys.argv.index("--") + 1])
    else:
        sys.stdout.reconfigure(encoding="utf-8"); d = json.load(open(sys.argv[2], encoding="utf-8")); print("\n".join(find(d, sys.argv[3])) if sys.argv[1] == "find" else json.dumps(d["nodes"].get(sys.argv[3], "no such node"), indent=0)[:4000])
