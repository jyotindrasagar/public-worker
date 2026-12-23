"""Node setups in a few words instead of pages of code: geometry nodes, materials, worlds.

    g = Graph.geometry("Ring", Count=60, Radius=4.0, Phase=0.0)         inputs become knobs on the modifier
    a = g.index() / g["Count"] * TAU + g["Phase"]                       plain sums make the math nodes
    pts = g.node("Points", Count=g["Count"], Position=g.vec(cos(a) * g["Radius"], sin(a) * g["Radius"], 0))
    g.out(g.node("InstanceOnPoints", Points=pts, Instance=slab, Rotation=g.euler(0, 0, a)))
    ob = g.on(name, Radius=5)                                           an object carrying it, with its knobs set

node(type, Socket=value, option=value): socket names as Blender shows them, spaces as _ ; options are Blender's lower case names.
A node used as a value means its first output; n["Name"] picks another. Look types up with nodes.py find.
"""

import math

import bpy

TAU = math.tau
KIND = {"VALUE": "NodeSocketFloat", "INT": "NodeSocketInt", "BOOLEAN": "NodeSocketBool", "VECTOR": "NodeSocketVector", "RGBA": "NodeSocketColor", "OBJECT": "NodeSocketObject", "COLLECTION": "NodeSocketCollection", "MATERIAL": "NodeSocketMaterial", "GEOMETRY": "NodeSocketGeometry"}


class Val:
    """An output socket that can be calculated with."""

    def __init__(self, g, s):
        self.g, self.s = g, s

    def __getitem__(self, name):
        n = self.s.node; return Val(self.g, self.g.pick(n.outputs, name, n))

    def _m(self, op, *a):
        if any(isinstance(x, (Val,)) and x.s.type in ("VECTOR", "RGBA", "ROTATION") or isinstance(x, tuple) for x in (self, *a)):
            n = self.g.raw("ShaderNodeVectorMath"); n.operation = "SCALE" if op == "MULTIPLY" and not (isinstance(a[0], tuple) or isinstance(a[0], Val) and a[0].s.type in ("VECTOR", "RGBA")) else op
            self.g.put(n.inputs[0], self)
            if n.operation == "SCALE":
                self.g.put(n.inputs["Scale"], a[0])
            else:
                for i, x in enumerate(a, 1):
                    self.g.put(n.inputs[i], x)
            return Val(self.g, n.outputs["Value"] if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else n.outputs["Vector"])
        n = self.g.raw("ShaderNodeMath"); n.operation = op
        for i, x in enumerate((self, *a)):
            self.g.put(n.inputs[i], x)
        return Val(self.g, n.outputs[0])

    def _r(self, op, a):
        n = self.g.raw("ShaderNodeMath"); n.operation = op; self.g.put(n.inputs[0], a); self.g.put(n.inputs[1], self); return Val(self.g, n.outputs[0])
    __add__ = __radd__ = lambda s, a: s._m("ADD", a)
    __sub__ = lambda s, a: s._m("SUBTRACT", a)
    __rsub__ = lambda s, a: s._r("SUBTRACT", a)
    __mul__ = __rmul__ = lambda s, a: s._m("MULTIPLY", a)
    __truediv__ = lambda s, a: s._m("DIVIDE", a)
    __rtruediv__ = lambda s, a: s._r("DIVIDE", a)
    __pow__ = lambda s, a: s._m("POWER", a)
    __mod__ = lambda s, a: s._m("FLOORED_MODULO", a)
    __neg__ = lambda s: s._m("MULTIPLY", -1.0)
    __lt__ = lambda s, a: s._m("LESS_THAN", a)
    __gt__ = lambda s, a: s._m("GREATER_THAN", a)

    @property
    def x(self): return self.g.xyz(self)[0]

    @property
    def y(self): return self.g.xyz(self)[1]

    @property
    def z(self): return self.g.xyz(self)[2]


def _fn(op, f):
    return lambda v, *a: v._m(op, *a) if isinstance(v, Val) else f(v, *a)


sin, cos, sqrt, floor, frac, absolute = _fn("SINE", math.sin), _fn("COSINE", math.cos), _fn("SQRT", math.sqrt), _fn("FLOOR", math.floor), _fn("FRACT", lambda v: v % 1), _fn("ABSOLUTE", abs)
low, high, dot, length, distance = _fn("MINIMUM", min), _fn("MAXIMUM", max), _fn("DOT_PRODUCT", None), _fn("LENGTH", None), _fn("DISTANCE", None)


def clamp(v, a=0.0, b=1.0):
    return low(high(v, a), b)


class Graph:
    def __init__(self, tree, prefixes):
        self.t, self.prefixes, self.knobs, self.count = tree, prefixes, {}, 0

    # ----- starting one
    @classmethod
    def geometry(cls, name, **knobs):
        """A geometry node group. Each knob: a number, True/False, a tuple (vector), or an object, collection or material."""
        t = bpy.data.node_groups.new(name, "GeometryNodeTree"); t.is_modifier = True; g = cls(t, ("GeometryNode", "FunctionNode", "ShaderNode", "")); t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        for k, v in knobs.items():
            kind = "NodeSocketBool" if isinstance(v, bool) else "NodeSocketInt" if isinstance(v, int) else "NodeSocketFloat" if isinstance(v, float) else "NodeSocketVector" if isinstance(v, tuple) else "NodeSocketObject" if isinstance(v, bpy.types.Object) else "NodeSocketCollection" if isinstance(v, bpy.types.Collection) else "NodeSocketMaterial"
            s = t.interface.new_socket(k, in_out="INPUT", socket_type=kind); s.default_value = v
        t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"); g.i, g.o = g.raw("NodeGroupInput"), g.raw("NodeGroupOutput"); g.knobs = {k: Val(g, g.i.outputs[k]) for k in knobs}; return g

    @classmethod
    def material(cls, name, **principled):
        m = bpy.data.materials.new(name); m.use_nodes = True; m.node_tree.nodes.clear(); g = cls(m.node_tree, ("ShaderNode", "")); g.m = m; g.o = g.raw("ShaderNodeOutputMaterial")
        if principled:
            g.surface(g.node("BsdfPrincipled", **principled))
        return g

    @classmethod
    def world(cls, scene, name="World"):
        w = bpy.data.worlds.new(name); w.use_nodes = True; w.node_tree.nodes.clear(); scene.world = w; g = cls(w.node_tree, ("ShaderNode", "")); g.o = g.raw("ShaderNodeOutputWorld"); return g

    # ----- nodes
    def raw(self, kind):
        n = self.t.nodes.new(kind); n.location = (self.count % 12 * 190 - 1200, -(self.count // 12) * 260); self.count += 1; return n

    def pick(self, socks, name, n):
        want = str(name).replace("_", " ").lower(); hit = [s for s in socks if s.name.lower() == want] or [s for s in socks if s.identifier.lower() == want.replace(" ", "_")]
        hit = [s for s in hit if s.enabled] or hit
        if not hit:
            raise ValueError(f"{n.bl_label} has no socket '{name}'. It has: " + ", ".join(dict.fromkeys(s.name for s in socks if s.enabled)))
        return hit[0]

    def node(self, kind, **kw):
        for p in self.prefixes:
            try:
                n = self.raw(p + kind); break
            except RuntimeError:
                continue
        else:
            raise ValueError(f"no node called {kind}")
        opts = {p.identifier for p in n.bl_rna.properties}
        for k, v in kw.items():
            if k in opts and k[0].islower():
                setattr(n, k, v)
        for k, v in kw.items():
            if not (k in opts and k[0].islower()):
                self.put(self.pick(n.inputs, k, n), v)
        return Val(self, next((s for s in n.outputs if s.enabled), None) or (n.outputs[0] if n.outputs else n.inputs[0]))

    def put(self, sock, v):
        if isinstance(v, (list,)):  # several into one (join geometry): last first, as Blender orders them
            for x in reversed(v):
                self.t.links.new(x.s, sock)
        elif isinstance(v, Val):
            self.t.links.new(v.s, sock)
        elif v is not None:
            if sock.type == "RGBA":
                v = hexcol(v) if isinstance(v, str) else (*v, 1) if len(v) == 3 else v
            elif sock.type in ("VECTOR", "ROTATION") and not hasattr(v, "__len__"):
                v = (v, v, v)
            elif sock.type == "INT":
                v = int(v)
            sock.default_value = v

    def __getitem__(self, k):
        return self.knobs[k]

    # ----- small words
    def index(self): return self.node("InputIndex")
    def position(self): return self.node("InputPosition") if "GeometryNode" in self.prefixes else self.node("NewGeometry")["Position"]
    def vec(self, x=0.0, y=0.0, z=0.0): return self.node("CombineXYZ", X=x, Y=y, Z=z)
    def xyz(self, v): n = self.node("SeparateXYZ", Vector=v); return n["X"], n["Y"], n["Z"]
    def euler(self, x=0.0, y=0.0, z=0.0): return self.node("EulerToRotation", Euler=self.vec(x, y, z))
    def noise(self, v=None, scale=1.0, detail=2.0, **kw): return self.node("TexNoise", Scale=scale, Detail=detail, **({"Vector": v} if v is not None else {}), **kw)
    def spread(self, v, a, b, c=0.0, d=1.0, smooth=False): return self.node("MapRange", Value=v, From_Min=a, From_Max=b, To_Min=c, To_Max=d, interpolation_type="SMOOTHSTEP" if smooth else "LINEAR")
    def object(self, o): return self.node("ObjectInfo", Object=o)["Geometry"]
    def join(self, *a): return self.node("JoinGeometry", Geometry=list(a))

    def rand(self, a=0.0, b=1.0, seed=0, id=None):
        return self.node("RandomValue", Min=a, Max=b, Seed=seed, **({"ID": id} if id is not None else {}))

    def mix(self, f, a, b, mode="MIX"):
        n = self.raw("ShaderNodeMix"); n.data_type = "RGBA"; n.blend_type = mode; s = [x for x in n.inputs if x.enabled]; self.put(s[0], f); self.put(s[1], a); self.put(s[2], b); return Val(self, next(x for x in n.outputs if x.enabled))

    def ramp(self, v, *stops, ease="EASE"):
        """stops: (place, colour) from 0 to 1"""
        n = self.raw("ShaderNodeValToRGB"); self.put(n.inputs[0], v); r = n.color_ramp; r.interpolation = ease
        while len(r.elements) < len(stops):
            r.elements.new(.5)
        for e, (p, c) in zip(r.elements, stops):
            e.position = p
        for e, (p, c) in zip(sorted(r.elements, key=lambda e: e.position), sorted(stops, key=lambda s: s[0])):
            e.color = hexcol(c)
        return Val(self, n.outputs[0])

    # ----- finishing
    def out(self, v): self.t.links.new(v.s, self.o.inputs[0]); return self
    surface = out
    def volume(self, v): self.t.links.new(v.s, self.o.inputs["Volume"]); return self

    def on(self, name, col=None, data=None, **knobs):
        o = bpy.data.objects.new(name, data or bpy.data.meshes.new(name)); (col or bpy.context.scene.collection).objects.link(o); m = o.modifiers.new(self.t.name, "NODES"); m.node_group = self.t
        for k, v in knobs.items():
            knob(m, k, v)
        return o


def knob(m, name, v, frame=None):
    """Sets a knob of a geometry nodes modifier; with frame it is keyframed there."""
    i = next(s.identifier for s in m.node_group.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "INPUT" and s.name == name)
    if hasattr(m, "properties"):  # Blender 5.2 and later
        x = getattr(m.properties.inputs, i); x.value = v
        if frame is not None:
            x.keyframe_insert("value", frame=frame)
    else:
        m[i] = v
        if frame is not None:
            m.keyframe_insert(f'["{i}"]', frame=frame)
    m.id_data.update_tag()


def hexcol(h):
    if not isinstance(h, str):
        return (*h, 1) if len(h) == 3 else h
    h = h.lstrip("#"); return (*[c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))], 1)
