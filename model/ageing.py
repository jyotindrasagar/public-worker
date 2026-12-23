"""Use and weather on any material: worn edges, dirt in corners, rust, stains, moss, dust, rain and snow. One key each, 0 to 1:

    material body paint color=#2f5d50 wear=.5 dirt=.4        material wall concrete stain=.4 moss=.5 dirt=.3

Every effect is a mask (where it sits) times a noise (so it breaks up), laid over what is there: colour, roughness, metal and relief
together. The masks read the shape itself, so they need no UVs. They work in Cycles and in baked textures; the quick preview engine
cannot see edges and corners, which is why pictures of such models are taken with Cycles.
"""

from graph import Graph, Val, absolute, clamp, high

THIN = "kit thin"  # carried by thin sheets, where all of the surface would count as edge

#         what it does, colour, second colour, roughness, metal (None keeps what is there), relief
KINDS = {"vary": ("every copy a little lighter or darker", None, None, None, None, 0),
         "stain": ("dark runs down the sides", "#2e2a24", "#4a4338", .75, None, 0),
         "wear": ("edges rubbed bare", "#b9bcc0", "#8d9094", .32, 1.0, -.25),
         "rust": ("rust from edges and corners", "#7a3414", "#2f150b", .92, 0.0, .6),
         "dirt": ("dirt in corners and gaps", "#2b241b", "#40362a", .92, 0.0, .15),
         "moss": ("moss on top and in damp corners", "#4c5f22", "#26340f", 1.0, 0.0, 1.0),
         "dust": ("dust on what faces up", "#a59d90", "#8f877b", .97, 0.0, .1),
         "wet": ("rain: darker, shiny, with puddles on level ground towards 1", None, None, None, None, 0),
         "snow": ("snow on what faces up", "#eef1f5", "#dfe6ef", .6, 0.0, .8)}
KEYS = tuple(KINDS) + tuple(k + "_color" for k in KINDS if k not in ("vary", "wet"))


def wanted(keys, number):
    return {k: max(0.0, min(1.0, number(keys[k]))) for k in KINDS if k in keys and number(keys[k]) > 0}


def add(m, amounts, colours=None):
    """Lays the effects over the Principled shader of a material. Returns it; size(m, metres) sets how big the patches are."""
    g = Graph(m.node_tree, ("ShaderNode", "")); g.count = 48; colours = colours or {}; p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"); m["kit aged"] = 1
    v = g.raw("ShaderNodeValue"); v.name = v.label = "Size"; v.outputs[0].default_value = 1.0; size = Val(g, v.outputs[0]); geo = g.node("NewGeometry"); n = geo["Normal"]; nz = n.z
    at = g.node("TexCoord")["Object"] / g.vec(size, size, size)  # one patch size for small and large things alike

    def now(sock):
        i = p.inputs[sock]; return Val(g, i.links[0].from_socket) if i.is_linked else tuple(i.default_value) if hasattr(i.default_value, "__len__") else i.default_value

    def patches(scale, seed, detail=5.0):
        return g.node("TexNoise", Vector=at + (seed * 3.7, seed * 1.9, seed * 5.3), Scale=scale, Detail=detail, Roughness=.62)
    cache = {}

    def once(k, f):
        if k not in cache:
            cache[k] = f()
        return cache[k]

    def shade(k, reach):  # 0 in the open, 1 deep in a corner
        def make():
            a = g.node("AmbientOcclusion", Distance=size * reach, samples=12, only_local=False); return 1.0 - a["AO"]
        return once(k, make)

    def edge():  # 1 on an outer edge, sharp or rounded, 0 on flat faces and in inner corners
        def make():
            b = g.node("Bevel", Radius=size * .03, samples=8); d = g.raw("ShaderNodeVectorMath"); d.operation = "DOT_PRODUCT"; g.put(d.inputs[0], b); g.put(d.inputs[1], n); turn = clamp((1.0 - Val(g, d.outputs["Value"])) * 5.0)
            inner = clamp((1.0 - g.node("AmbientOcclusion", Distance=size * .03, samples=12, inside=True, only_local=True)["AO"]) * 2.4)  # rounded edges: near one, there is little material behind the surface
            thin = g.node("Attribute", attribute_name=THIN)["Factor"]; return high(turn, inner * (1.0 - thin)) * g.spread(shade("near", .03), .22, .5, 1.0, 0.0, smooth=True)
        return once("edge", make)
    up = once("up", lambda: g.spread(nz, .15, .85, 0.0, 1.0, smooth=True)); side = once("side", lambda: g.spread(absolute(nz), .35, .75, 1.0, 0.0, smooth=True)); corner = lambda: shade("corner", .11)

    def cover(k, a):
        """Where the effect sits: 0 to 1."""
        if k == "wear":
            return g.spread(edge() * (.55 + a * .6) + (patches(7, 1) - .5) * 1.5 + (patches(34, 11) - .5) * .5, .68 - a * .4, .76 - a * .4, 0.0, 1.0, smooth=True) * g.spread(edge(), .02, .14)
        if k == "dirt":
            return g.spread(corner() * (1.5 + a * 2.2) + (patches(5, 2) - .5) * 1.1, .38, 1.0, 0.0, .6 + a * .38, smooth=True)
        if k == "rust":
            big = patches(2.6, 3); return g.spread(big + edge() * .22 + corner() * .28 + (patches(16, 4) - .5) * .28, .80 - a * .42, .87 - a * .40, 0.0, 1.0, smooth=True)
        if k == "moss":
            return g.spread(up * .42 + corner() * .55 + (patches(3.2, 5) - .5) * 1.25 + (patches(24, 6) - .5) * .35, .66 - a * .55, .80 - a * .52, 0.0, 1.0, smooth=True)
        if k == "snow":
            return g.spread(nz + (patches(6, 12) - .5) * .5 + (patches(30, 13) - .5) * .2, 1.0 - a * .8, 1.12 - a * .8, 0.0, 1.0, smooth=True)
        if k == "dust":
            return up * g.spread(patches(4, 7), .3, .75, .35, 1.0, smooth=True) * (a * .9)
        run = g.node("TexNoise", Vector=at * (22.0, 22.0, .9), Scale=1.0, Detail=4.0, Roughness=.55); return side * g.spread(run + (patches(2.2, 8) - .5) * .5, .62 - a * .22, .86 - a * .16, 0.0, .35 + a * .5, smooth=True)
    colour, rough, metal, relief, water = now("Base Color"), now("Roughness"), now("Metallic"), None, None; one = lambda a, b, f: a * (1.0 - f) + f * b if isinstance(a, Val) else f * (b - a) + a
    if "vary" in amounts:
        f = 1.0 + (g.node("ObjectInfo")["Random"] - .5) * (amounts["vary"] * .7); colour = g.mix(1.0, colour, g.vec(f, f, f), "MULTIPLY")
    for k in KINDS:  # the order things happen in: stains, bare edges, rust on the bare metal, dirt, moss, dust, then the weather
        if k not in amounts or k == "vary":
            continue
        if k == "wet":  # water fills the pores: rough things darken, smooth ones only shine; level places collect it
            a = amounts[k]; pool = g.spread(nz, .93, .985, 0.0, 1.0, smooth=True) * g.spread(patches(2.0, 14) + (patches(9, 15) - .5) * .12, .78 - a * .34, .82 - a * .34, 0.0, 1.0, smooth=True); film = clamp(pool + a * .75); soak = g.spread(rough, .25, .75, 0.0, .5) if isinstance(rough, Val) else max(0.0, min(.5, rough - .25)); f = 1.0 - film * soak
            colour = g.mix(1.0, colour, g.vec(f, f, f), "MULTIPLY"); rough = one(rough, .16, film * .85); rough = one(rough, .015, pool); water = pool; continue
        _, c1, c2, r, met, lift = KINDS[k]; c1 = colours.get(k, c1); c2 = c2 if k not in colours else None; f = cover(k, amounts[k]); tone = g.mix(clamp(g.spread(patches(13, 9), .32, .68)), c2 or darker(c1), c1)
        colour = g.mix(f, colour, tone); rough = one(rough, r, f); metal = metal if met is None else one(metal, met, f)
        if lift:
            bumpy = f * lift * (.55 + patches(38 if k == "moss" else 60, 10) * .9); relief = bumpy if relief is None else relief + bumpy
    for s, val in (("Base Color", colour), ("Roughness", rough), ("Metallic", metal)):
        if isinstance(val, Val):
            g.put(p.inputs[s], val)
    if relief is not None:
        old = now("Normal") if p.inputs["Normal"].is_linked else None; b = g.node("Bump", Strength=.55, Distance=size * .006, Height=relief)
        if old is not None:
            g.put(b.s.node.inputs["Normal"], old)
        g.put(p.inputs["Normal"], b)
    if water is not None and p.inputs["Normal"].is_linked:  # a puddle is level, whatever lies under it
        n = g.raw("ShaderNodeMix"); n.data_type = "VECTOR"; s = [x for x in n.inputs if x.enabled]; bumpy = now("Normal"); g.put(s[0], water); g.put(s[1], bumpy); g.put(s[2], geo["Normal"]); g.put(p.inputs["Normal"], Val(g, next(x for x in n.outputs if x.enabled)))
    return m


def darker(h):
    h = h.lstrip("#"); return "#" + "".join(f"{int(int(h[i:i + 2], 16) * .55):02x}" for i in (0, 2, 4))


def size(m, metres):
    """The size the patches are made for: about that of the whole thing."""
    n = m.node_tree.nodes.get("Size")
    if n:
        n.outputs[0].default_value = max(1e-4, metres)


def aged(o):
    return any(s.material and s.material.get("kit aged") for s in o.material_slots)


def thin(o, finished, metres):
    """Marks a part made of thin sheet (finished: its mesh with all modifiers), so that only its real edges wear."""
    if not aged(o) or THIN in o.data.attributes:
        return
    import bmesh
    bm = bmesh.new(); bm.from_mesh(finished); area = sum(f.calc_area() for f in bm.faces); vol = abs(bm.calc_volume()); shut = all(not e.is_boundary for e in bm.edges); bm.free()
    if shut and area and 2 * vol / area < metres * .035:
        a = o.data.attributes.new(THIN, "FLOAT", "POINT"); a.data.foreach_set("value", [1.0] * len(o.data.vertices))
