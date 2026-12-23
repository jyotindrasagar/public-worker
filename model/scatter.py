"""Many small things over a surface: grass, stones, leaves, screws, drops.

In a model:         grass = scatter blade tuft on hill count=400 size=.7,1.2 slope=40 patchy=.5
In your own scene:  scatter("Grass", hill, [blade, tuft], count=20000, patchy=.6)     copies stay instances, so a hundred thousand are fine
Everything is a knob on the modifier afterwards: count, size, slope, gap, tilt, sink, clumps, seed.
"""

import math

import bpy

from graph import TAU, Graph, Val, cos, high, knob

DEG = math.pi / 180


def pin(socks, name):
    """The socket of that name that is in use (nodes that change with their type have several)."""
    return next(s for s in socks if s.name == name and s.enabled)


def tree(things, real, ground_):
    """things: one list of (object or collection, matrix or None) per thing. Real: turn the copies into mesh; off, they all share one, which is what
    lets a hundred thousand of them weigh nothing. Only baking and exporting need it on."""
    g = Graph.geometry("Scatter", Surface=ground_, Count=100, Density=0.0, Smallest=.8, Largest=1.2, Slope=60.0, Gap=0.0, Tilt=0.0, Follow=0.0, Sink=0.0, Patchy=0.0, Clump=1.0, Seed=0, Real=bool(real)); k = g.knobs

    def make(kind, out=0, options=None, **socks):
        n = g.raw(kind)
        for a, b in (options or {}).items():
            setattr(n, a, b)
        for a, b in socks.items():
            g.put(pin(n.inputs, a.replace("_", " ")), b)
        return Val(g, pin(n.outputs, out) if isinstance(out, str) else [s for s in n.outputs if s.enabled][out])
    seed = lambda i: k["Seed"] * 11 + i
    ground = g.node("RealizeInstances", Geometry=g.node("ObjectInfo", Object=k["Surface"], transform_space="RELATIVE")["Geometry"]); flat = g.node("InputNormal").z > cos(k["Slope"] * DEG)
    area = make("GeometryNodeAttributeStatistic", "Sum", {"domain": "FACE"}, Geometry=ground, Selection=flat, Attribute=g.node("InputMeshFaceArea")); want = high(k["Count"], k["Density"] * area)
    many = (want * (1.4 + k["Patchy"] * 11.0) + 30.0) / high(area, 1e-9)  # more than asked for: the clumps take some away, the rest is cut to the exact number
    laid = []
    for way in ("RANDOM", "POISSON"):
        n = g.raw("GeometryNodeDistributePointsOnFaces"); n.distribute_method = way; g.put(n.inputs["Mesh"], ground); g.put(n.inputs["Selection"], flat); g.put(n.inputs["Seed"], k["Seed"])
        if way == "RANDOM":
            g.put(n.inputs["Density"], many)
        else:
            g.put(n.inputs["Density Max"], many); g.put(n.inputs["Distance Min"], k["Gap"])
        laid.append(make("GeometryNodeStoreNamedAttribute", 0, {"data_type": "FLOAT_VECTOR", "domain": "POINT"}, Geometry=Val(g, n.outputs["Points"]), Name="ground", Value=Val(g, n.outputs["Normal"])))
    pts = make("GeometryNodeSwitch", 0, {"input_type": "GEOMETRY"}, Switch=k["Gap"] > 0.0, **{"False": laid[0], "True": laid[1]}); normal = make("GeometryNodeInputNamedAttribute", 0, {"data_type": "FLOAT_VECTOR"}, Name="ground")
    clump = g.node("TexNoise", Vector=g.position(), W=k["Seed"] * 1.37, Scale=1.0 / high(k["Clump"], 1e-6), Detail=2.0, noise_dimensions="4D"); out_of = (clump + (g.rand(0.0, 1.0, seed(6)) - .5) * .12) < (k["Patchy"] > 1e-4) * (.38 + k["Patchy"] * .22)  # soft borders
    pts = make("GeometryNodeDeleteGeometry", 0, {"domain": "POINT"}, Geometry=pts, Selection=out_of); pts = make("GeometryNodeSortElements", 0, {"domain": "POINT"}, Geometry=pts, Sort_Weight=g.rand(0.0, 1.0, seed(7)))
    pts = make("GeometryNodeDeleteGeometry", 0, {"domain": "POINT"}, Geometry=pts, Selection=g.index() > want - .5); pts = make("GeometryNodeSetPosition", 0, None, Geometry=pts, Offset=normal * (k["Sink"] * -1.0)); parts = []
    for one in things:
        bits = []
        for o, mat in one:
            x = g.node("CollectionInfo", Collection=o, transform_space="ORIGINAL") if isinstance(o, bpy.types.Collection) else g.node("ObjectInfo", Object=o, transform_space="ORIGINAL")["Geometry"]
            if mat is not None:
                loc, rot, sc = mat.decompose(); x = g.node("Transform", Geometry=x, Translation=tuple(loc), Rotation=tuple(rot.to_euler()), Scale=tuple(sc))
            bits.append(x)
        parts.append(g.node("GeometryToInstance", Geometry=g.join(*bits) if len(bits) > 1 else bits[0]))
    lean = k["Tilt"] * DEG; rot = g.node("RotateRotation", Rotation=g.node("AlignRotationToVector", Factor=k["Follow"], Vector=normal, axis="Z"), Rotate_By=g.euler(g.rand(-1.0, 1.0, seed(1)) * lean, g.rand(-1.0, 1.0, seed(2)) * lean, g.rand(0.0, TAU, seed(3))), rotation_space="LOCAL")
    which = make("FunctionNodeRandomValue", 0, {"data_type": "INT"}, Min=0, Max=len(things) - 1, Seed=seed(4)); big = g.rand(k["Smallest"], k["Largest"], seed(5))
    inst = g.node("InstanceOnPoints", Points=pts, Instance=g.join(*parts) if len(parts) > 1 else parts[0], Pick_Instance=True, Instance_Index=which, Rotation=rot, Scale=g.vec(big, big, big)); g.out(make("GeometryNodeSwitch", 0, {"input_type": "GEOMETRY"}, Switch=k["Real"], **{"False": inst, "True": g.node("RealizeInstances", Geometry=inst)})); return g.t


def scatter(name, surface, things, count=100, density=0.0, size=(.8, 1.2), slope=60, gap=0.0, tilt=0.0, follow=0.0, sink=0.0, patchy=0.0, clump=None, seed=0, real=False, col=None, onto=None):
    """Lengths in metres, density per square metre, slope: steepest ground in degrees. things: objects, or lists of (object, matrix) for one made of
    several parts, or collections. follow: 0 stands upright, 1 leans with the ground. patchy: 0 even, 1 strong clumps of about `clump` metres."""
    t = tree([x if isinstance(x, (list, tuple)) else [(x, None)] for x in things], real, surface); o = onto
    if o is None:
        o = bpy.data.objects.new(name, bpy.data.meshes.new(name)); (col or bpy.context.scene.collection).objects.link(o)
    m = o.modifiers.new("Scatter", "NODES"); m.node_group = t; bpy.context.view_layer.update()
    for k, v in (("Surface", surface), ("Count", int(0 if density else count)), ("Density", float(density)), ("Smallest", float(size[0])), ("Largest", float(size[-1])), ("Slope", float(slope)), ("Gap", float(gap)), ("Tilt", float(tilt)), ("Follow", float(follow)), ("Sink", float(sink)), ("Patchy", float(patchy)), ("Clump", float(clump or max(surface.dimensions) / 6 or 1)), ("Seed", int(seed))):
        knob(m, k, v)
    return o
