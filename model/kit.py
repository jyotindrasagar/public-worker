"""Models in Blender from a few short lines. Runs inside the open Blender (live) or in one without a window: same code.

    model Desk lamp
    units cm
    material shade paint color=#c8452b rough=.35
    base  = cyl 9 2 | bevel .4 | mat steel
    pole  = cyl .8 38 | on base | mat steel
    shade = lathe 3,9 9,0 | shell .3 | at 0 0 34 | mat shade

One line, one part: `name = shape numbers | step | step`. Steps become normal Blender modifiers in that order, so the user can
open the file and change any of them. Shapes stand on z = 0, centred on x and y; inside cut and add they are centred on `at`.
Numbers may be sums without spaces (w/2-1) using names set with `let w = 40`. Everything belongs to one collection named after
the model; building it again replaces only that collection. HELP below is the whole language.
"""

import ast
import math
import operator
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

import ageing
import assets
import building
import clay
import library
import scatter as spread
from graph import knob

HELP = """LINES  model Name | units m,cm,mm,in | let a = 3 | material NAME PRESET key=value.. | part = shape .. | step .. | group g = a b c | at.. | copies..
SHAPES box x y z [r=corner radius seen from above] | cyl r h [r2=top radius] [segs] | tube outer inner h | sphere r | ico r detail | torus R r | plane x y
  lathe r,z r,z ..  (spun around z) | extrude h x,y x,y .. [round=] (outline pushed up) | loft z,w,d,r z,w,d,r .. (rounded rectangles joined; r=w/2 gives circles)
  land x y height [seed=] [size= of the hills] [kind=hills|mountains|dunes] [res=160] (ground with relief, solid below)
  sweep r x,y,z x,y,z .. [smooth=1] [flat=w,h] (tube or bar along a path) | text "words" size depth [font=path] | import path | copy part
  asset NAME [variant=a] (a tree, car, bench.. found with studio_library; only at rot scale on array radial hide after it; it stays in its own file and weighs nothing here)
  building w d [floors=3] [style=city|brick|modern|industrial|house|plain] [roof=flat|gable|hip|shed] [shop=1] [balcony=0-1] [lit=0-1 windows with light] [storey=] [bay= width of a window field]
    [plan=L|U|x,y/x,y/..] [pitch=] [chimney=n] [seed=] (a group of NAME.wall .trim .frame .glass .door .roof .metal .lamp; dress it with `material NAME.wall brick tex=..`, or `material wall ..` for all)
  clay [detail=100 up to 320] [melt= how far shapes flow together] then steps that shape it, organic things: | ball x,y,z r | egg x,y,z rx,ry,rz [rot=] | limb r,r2,.. x,y,z x,y,z .. (along a soft line, thick to thin)
    | block x,y,z w,d,h [soft=] [rot=] | ring x,y,z R r [axis=] | dig SHAPE.. | slice x,y,z nx,ny,nz (cut flat, off where n points) | ridge height width x,y,z .. | crease depth width x,y,z .. (lines on the surface near these points)
    | gyroid cell thick (flowing lattice) | relax n | grain strength size [kind=rough|rock|bark|scales|wrinkle|soft]; both=1 mirrors left and right, melt= per step. Big masses first, grain last
  scatter part part.. on part [count=100 | density= per m2] [size=.8,1.2] [slope=60 steepest ground] [gap= between them] [tilt= degrees] [follow=1 leans with the ground]
    [sink=] [patchy=0-1 clumps] [clump= their size] [seed=]   (the scattered parts or groups themselves disappear)
STEPS  at x y z | rot x y z (degrees) | scale s or x y z | on part [gap] (stands on its top) | bevel w [segs=3] [angle=30] | subsurf n | shell t (inwards; -t outwards)
  cut SHAPE.. at=x,y,z [at=..] [rot=] or cut part | add SHAPE.. or add part | keep part (intersection) | panel top|bottom|front|back|left|right inset depth
  mirror x [y] [z] (around the model's middle) | array n dx dy dz | radial n [axis=z] (around the model's middle) | twist deg [axis] | bend deg [axis] | taper f [axis]
  noise strength size | smooth deg | flat | mat NAME | hide      (cut, add, keep: hide=0 leaves the other part visible)
GROUP  steps at, rot, scale, on, copies n dx dy dz, radial n (linked copies: change one, all follow)
MATERIAL presets: steel brushed aluminium gold copper brass chrome iron plastic rubber paint wood darkwood leather fabric concrete stone ceramic glass glass_dark (windows from outside) skin emit
  keys: color=#hex color2=#hex metal rough bump scale (size of the grain) glow alpha
  photo texture: tex=NAME from studio_library (or a folder), at real size; then scale= times larger, turn= degrees on floors, tip= on walls, bump= depth. tex= also takes ready materials
  age, each 0-1: wear (bare edges) dirt (corners) rust stain (runs) moss dust wet (1 = puddles) snow vary (between copies); wear_color=#hex and so on; patch= size of the patches"""

PRESETS = {  # metals as bright as measured (bare metal is never darker than 180 of 255); colour, second colour, metal, rough, bump, grain scale, kind of grain
    "steel": ("#c4c7c7", "#b7babb", 1, .32, .02, 60, "noise"), "brushed": ("#cfd1d2", "#b9bcbe", 1, .36, .05, 90, "lines"), "aluminium": ("#f2f3f3", "#e6e7e8", 1, .3, .02, 70, "noise"),
    "gold": ("#ffe29b", "#f8d888", 1, .2, .01, 40, "noise"), "copper": ("#efb698", "#e2a283", 1, .28, .02, 40, "noise"), "brass": ("#f4e4ad", "#e8d598", 1, .27, .02, 40, "noise"), "chrome": ("#d6d8d9", "#d6d8d9", 1, .05, 0, 40, "noise"), "iron": ("#2f2d2b", "#26231f", 0, .5, .18, 22, "noise"),
    "plastic": ("#2b2d31", "#2b2d31", 0, .42, .01, 120, "noise"), "rubber": ("#17181a", "#1d1e20", 0, .82, .05, 160, "noise"), "paint": ("#b8412c", "#b03c28", 0, .34, .01, 80, "noise"),
    "wood": ("#a8774a", "#7d5230", 0, .52, .08, 9, "wood"), "darkwood": ("#4b2e1e", "#2f1c12", 0, .45, .08, 9, "wood"), "leather": ("#5a3524", "#452619", 0, .55, .22, 130, "cells"), "fabric": ("#6d7480", "#5c626d", 0, .92, .25, 260, "weave"),
    "concrete": ("#8d8a85", "#76736e", 0, .88, .2, 7, "noise"), "stone": ("#77716a", "#5a554f", 0, .8, .35, 5, "cells"), "ceramic": ("#ece8e0", "#e6e1d8", 0, .16, .005, 20, "noise"), "glass": ("#f4f8f8", "#f4f8f8", 0, .02, 0, 20, "noise"), "glass_dark": ("#10151a", "#10151a", 0, .03, 0, 20, "noise"),
    "skin": ("#c58c6c", "#b47a5d", 0, .5, .06, 120, "noise"), "emit": ("#ffd9a0", "#ffd9a0", 0, .5, 0, 20, "noise")}
UNITS = {"m": 1, "cm": .01, "mm": .001, "in": .0254}
AX = {"x": 0, "y": 1, "z": 2}


class Bad(ValueError):
    pass


# ---------- reading the lines ----------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FN = {"sin": lambda d: math.sin(math.radians(d)), "cos": lambda d: math.cos(math.radians(d)), "tan": lambda d: math.tan(math.radians(d)), "sqrt": math.sqrt, "min": min, "max": max, "abs": abs}


def number(t, names):
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id in names:
            return names[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FN:
            return _FN[n.func.id](*[ev(a) for a in n.args])
        raise Bad(f"'{t}' is not a number")
    try:
        return float(ev(ast.parse(re.sub(r"(?<![\w.])\.(\d)", r"0.\1", t), mode="eval").body))
    except SyntaxError:
        raise Bad(f"'{t}' is not a number") from None


def split(t, sep):
    """Splits outside quotes and brackets."""
    out, depth, q, cur = [], 0, False, ""
    for ch in t:
        q ^= ch == '"'
        if not q:
            depth += (ch == "(") - (ch == ")")
        if ch == sep and not q and depth == 0:
            out.append(cur); cur = ""
        else:
            cur += ch
    return out + [cur]


def words(t):
    out = []
    for w in split(t.replace("\t", " "), " "):
        if w:
            out.append(w)
    return out


class Step:
    """word, positional arguments, key=value pairs (a repeated key keeps all its values)"""

    def __init__(self, text, names):
        w = words(text.strip())
        if not w:
            raise Bad("empty step (two | in a row?)")
        self.name, self.names, self.a, self.k = w[0].lower(), names, [], {}
        for x in w[1:]:
            m = re.match(r"([A-Za-z]\w*)=(.+)$", x)
            if m:
                self.k.setdefault(m[1], []).append(m[2])
            else:
                self.a.append(x)

    def num(self, i, default=None):
        if i < len(self.a):
            return number(self.a[i], self.names)
        if default is None:
            raise Bad(f"{self.name} needs more numbers")
        return default

    def nums(self):
        return [number(x, self.names) for x in self.a]

    def key(self, k, default=None):
        return number(self.k[k][-1], self.names) if k in self.k else default

    def vec(self, s):
        v = [number(x, self.names) for x in split(s, ",")]
        return v

    def points(self, a=None):
        return [self.vec(x) for x in (self.a if a is None else a)]


def parse(text):
    p = {"model": "Model", "unit": 1.0, "names": {}, "materials": {}, "parts": [], "lines": []}
    for n, raw in enumerate(text.splitlines(), 1):
        line = split(raw, "#")[0] if not re.search(r"=#", raw) else re.sub(r"\s#(?![0-9a-fA-F]{3,8}\b).*$", "", raw)
        line = line.strip()
        if not line:
            continue
        try:
            m = re.match(r"(model|units|let|material)\s+(.+)$", line)
            if m:
                k, rest = m[1], m[2].strip()
                if k == "model":
                    p["model"] = rest[:50]; key = "model"
                elif k == "units":
                    p["unit"] = UNITS[rest] if rest in UNITS else (_ for _ in ()).throw(Bad(f"units are {', '.join(UNITS)}")); key = "units"
                elif k == "let":
                    a, b = rest.split("=", 1); p["names"][a.strip()] = number(b.strip().replace(" ", ""), p["names"]); key = "let " + a.strip()
                else:
                    s = Step(rest, p["names"]); nm = words(rest)[0]; p["materials"][nm] = (s.a[0].lower() if s.a else nm.lower(), {a: b[-1] for a, b in s.k.items()}); key = "material " + nm
            else:
                m = re.match(r"(group\s+)?([A-Za-z_][\w.-]*)\s*=\s*(.+)$", line)
                if not m:
                    raise Bad("expected `name = shape ... | step ...`")
                steps = [Step(x, dict(p["names"])) for x in split(m[3], "|")]
                if m[1]:
                    steps[0].members = words(split(m[3], "|")[0])
                p["parts"].append((m[2], bool(m[1]), steps, n)); key = m[2]
            p["lines"].append((key, line))
        except Bad as e:
            raise Bad(f"line {n} ({line[:60]}): {e}") from None
    seen = set()
    for nm, *_ in p["parts"]:
        if nm in seen:
            raise Bad(f"two parts are called {nm}")
        seen.add(nm)
    if not p["parts"]:
        raise Bad("no parts given")
    return p


def merge(old, new):
    """An edit sends only the changed lines: same name replaces, a new one is added, `delete name` removes."""
    rows, order = {k: l for k, l in parse(old)["lines"]}, [k for k, _ in parse(old)["lines"]]
    for raw in new.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        d = re.match(r"delete\s+(.+)$", line)
        if d:
            if d[1] not in rows:
                raise Bad(f"nothing called {d[1]} to delete")
            order.remove(d[1]); rows.pop(d[1]); continue
        m = re.match(r"(model|units)\s|(let|material)\s+([\w.-]+)|(?:group\s+)?([A-Za-z_][\w.-]*)\s*=", line)
        if not m:
            raise Bad(f"not understood: {line[:60]}")
        k = m[1] or (f"{m[2]} {m[3]}" if m[2] else m[4])
        if k not in rows:
            order.insert(len([x for x in order if x.split(' ')[0] in ("model", "units", "let", "material")]) if m[1] or m[2] else len(order), k)
        rows[k] = line
    return "\n".join(rows[k] for k in order)


# ---------- shapes ----------
def ring(n, r, z=0.0):
    return [Vector((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z)) for i in range(n)]


def rounded(pts, r, segs=6):
    """Outline with every corner rounded; the radius shrinks where an edge is too short."""
    if not r:
        return [Vector((*p[:2], 0)) for p in pts]
    out, n = [], len(pts)
    for i in range(n):
        a, b, c = (Vector((*pts[(i + d) % n][:2], 0)) for d in (-1, 0, 1)); u, v = (a - b), (c - b); lu, lv = u.length, v.length
        if lu < 1e-9 or lv < 1e-9:
            continue
        u.normalize(); v.normalize(); ang = u.angle(v)
        if ang > math.pi - .01:
            out.append(b); continue
        t = min(r / math.tan(ang / 2), lu * .4999, lv * .4999); rr = t * math.tan(ang / 2); mid = b + (u + v).normalized() * (rr / math.sin(ang / 2)); p0, p1 = b + u * t, b + v * t
        a0 = math.atan2(p0.y - mid.y, p0.x - mid.x); d = (math.atan2(p1.y - mid.y, p1.x - mid.x) - a0 + math.pi) % (2 * math.pi) - math.pi
        out += [mid + Vector((math.cos(a0 + d * k / segs), math.sin(a0 + d * k / segs), 0)) * rr for k in range(segs + 1)]
    clean = [p for i, p in enumerate(out) if (p - out[i - 1]).length > 1e-7]
    return clean


def skin(bm, rings, close=False, cap=True):
    """Joins rings of equal length into a surface."""
    vs = [[bm.verts.new(p) for p in r] for r in rings]; n = len(vs[0])
    for i in range(len(vs) - (0 if close else 1)):
        a, b = vs[i], vs[(i + 1) % len(vs)]
        for k in range(n):
            bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]))
    if cap and not close:
        bm.faces.new(vs[0][::-1]); bm.faces.new(vs[-1])


def outline(bm, pts, h):
    area = sum(a.x * b.y - b.x * a.y for a, b in zip(pts, pts[1:] + pts[:1]))
    pts = pts if area > 0 else pts[::-1]; skin(bm, [pts, [p + Vector((0, 0, h)) for p in pts]])


def path(pts, smooth, per=8):
    P = [Vector((*p, *([0] * (3 - len(p))))) for p in pts]
    if not smooth or len(P) < 3:
        return P
    out = []
    for i in range(len(P) - 1):
        a, b, c, d = P[max(0, i - 1)], P[i], P[i + 1], P[min(len(P) - 1, i + 2)]
        for k in range(per):
            t = k / per; out.append(.5 * ((2 * b) + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return out + [P[-1]]


def sweep(bm, prof, pts):
    """A profile carried along a path without twisting; corners are mitred so the thickness stays."""
    n, T = len(pts), []
    for i in range(n):
        a = (pts[i] - pts[i - 1]).normalized() if i else None; b = (pts[i + 1] - pts[i]).normalized() if i < n - 1 else None
        T.append(((a + b).normalized() if (a + b).length > 1e-6 else a, 1 / max(.25, math.cos(a.angle(b) / 2)), (a - b)) if a and b else (a or b, 1, None))
    t = T[0][0]; x = (Vector((0, 0, 1)) if abs(t.z) < .9 else Vector((0, 1, 0))).cross(t).normalized(); rings = []
    for i in range(n):
        if i:
            q = T[i - 1][0].rotation_difference(T[i][0]); x = (q @ x); x = (x - T[i][0] * x.dot(T[i][0])).normalized()
        y = T[i][0].cross(x); r = []
        for p in prof:
            v = x * p.x + y * p.y
            if T[i][2] is not None and T[i][1] > 1.0005:
                s = T[i][2].normalized(); v = v + s * v.dot(s) * (T[i][1] - 1)
            r.append(pts[i] + v)
        rings.append(r)
    skin(bm, rings)


def land(bm, s, u):
    """Ground from noise: rolling hills, ridged mountains or wind-blown dunes; flat below, so it is a solid."""
    from mathutils import noise
    x, y, h = (s.num(i) * u for i in range(3)); kind = s.k.get("kind", ["hills"])[-1]; res = int(max(8, min(400, s.key("res", 160)))); big = (s.key("size", 0) or 0) * u or max(x, y) / 3; sd = (s.key("seed", 0) or 0) * 17.31; nx, ny = (res, max(8, round(res * y / x))) if x >= y else (max(8, round(res * x / y)), res)
    if kind not in ("hills", "mountains", "dunes"):
        raise Bad("land is hills, mountains or dunes")

    def up(px, py):
        v = Vector((px / big + sd, py / big - sd, sd * .7))
        if kind == "mountains":
            w = v * .55; return noise.ridged_multi_fractal(w, 1.15, 2.05, 6, .95, 1.5) * .8 + noise.fractal(w * .6, 1.0, 2.0, 3) * .9
        if kind == "dunes":
            w = noise.fractal(v * .7, 1.0, 2.0, 3); a = (px / big * 2.2 + w * 1.3) % 1.0; t = a / .70 if a < .70 else (1 - a) / .30; return (t * t * (1.9 - .9 * t) - max(0, t - .93) * .8) * (.75 + w * .5)
        return noise.fractal(v, 1.05, 2.0, 6)
    H = [[up(x * (i / nx - .5), y * (j / ny - .5)) for i in range(nx + 1)] for j in range(ny + 1)]; lo, hi = min(map(min, H)), max(map(max, H)); base = h * .15; top = [[bm.verts.new((x * (i / nx - .5), y * (j / ny - .5), base + h * (H[j][i] - lo) / max(hi - lo, 1e-9))) for i in range(nx + 1)] for j in range(ny + 1)]
    for j in range(ny):
        for i in range(nx):
            bm.faces.new((top[j][i], top[j][i + 1], top[j + 1][i + 1], top[j + 1][i]))
    rim = [top[0][i] for i in range(nx + 1)] + [top[j][nx] for j in range(1, ny + 1)] + [top[ny][i] for i in range(nx - 1, -1, -1)] + [top[j][0] for j in range(ny - 1, 0, -1)]; low = [bm.verts.new((v.co.x, v.co.y, 0)) for v in rim]
    for a in range(len(rim)):
        b = (a + 1) % len(rim); bm.faces.new((rim[b], rim[a], low[a], low[b]))
    bm.faces.new(low[::-1])


def text_mesh(s, u):
    c = bpy.data.curves.new("kit text", "FONT"); c.body = s.a[0].strip('"'); c.size, c.extrude = s.num(1, 10) * u, s.num(2, 1) * u / 2; c.align_x = "CENTER"
    if "font" in s.k:
        c.font = bpy.data.fonts.load(s.k["font"][-1].strip('"'), check_existing=True)
    o = bpy.data.objects.new("kit text", c); bpy.context.scene.collection.objects.link(o); bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get())); bpy.data.objects.remove(o); bpy.data.curves.remove(c); return me


def shape(s, u, find, centred=False):
    """-> mesh, in metres"""
    k, bm = s.name, bmesh.new(); segs = int(s.key("segs", 0) or 0)

    def round_segs(r):
        return segs or (24 if r < .02 else 48 if r < .1 else 64 if r < .5 else 96)
    if k == "box":
        x, y, z = (s.num(i) * u for i in range(3)); outline(bm, rounded([(-x / 2, -y / 2), (x / 2, -y / 2), (x / 2, y / 2), (-x / 2, y / 2)], (s.key("r", 0) or 0) * u, 8), z)
    elif k == "cyl":
        r, h = s.num(0) * u, s.num(1) * u; r2 = s.key("r2"); r2 = r if r2 is None else r2 * u; n = segs or (int(s.num(2)) if len(s.a) > 2 else round_segs(max(r, r2)))
        if r2 < 1e-6:
            b = [bm.verts.new(p) for p in ring(n, r)]; t = bm.verts.new((0, 0, h)); bm.faces.new(b[::-1]); [bm.faces.new((b[i], b[(i + 1) % n], t)) for i in range(n)]
        else:
            skin(bm, [ring(n, r), ring(n, r2, h)])
    elif k == "tube":
        a, b, h = s.num(0) * u, s.num(1) * u, s.num(2) * u; n = round_segs(a); a, b = max(a, b), min(a, b); skin(bm, [ring(n, a), ring(n, a, h), ring(n, b, h), ring(n, b)], close=True)
    elif k == "sphere":
        r = s.num(0) * u; n = round_segs(r); bmesh.ops.create_uvsphere(bm, u_segments=n, v_segments=n // 2, radius=r); bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, r))
    elif k == "ico":
        r = s.num(0) * u; bmesh.ops.create_icosphere(bm, subdivisions=int(s.num(1, 3)), radius=r); bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, r))
    elif k == "torus":
        R, r = s.num(0) * u, s.num(1) * u; n = round_segs(R); skin(bm, [[Vector(((R + r * math.cos(b)) * math.cos(a), (R + r * math.cos(b)) * math.sin(a), r + r * math.sin(b))) for b in (2 * math.pi * j / 20 for j in range(20))] for a in (2 * math.pi * i / n for i in range(n))], close=True)
    elif k == "plane":
        x, y = s.num(0) * u, s.num(1) * u; bm.faces.new([bm.verts.new(p) for p in ((-x / 2, -y / 2, 0), (x / 2, -y / 2, 0), (x / 2, y / 2, 0), (-x / 2, y / 2, 0))])
    elif k == "lathe":
        P = [(p[0] * u, p[1] * u) for p in s.points()]
        if len(P) < 2:
            raise Bad("lathe needs at least two r,z points")
        n = round_segs(max(p[0] for p in P)); rows = [[bm.verts.new((0, 0, z))] if r < 1e-7 else [bm.verts.new(v) for v in ring(n, r, z)] for r, z in P]
        for a, b in zip(rows, rows[1:]):
            for i in range(n):
                f = [a[i % len(a)], a[(i + 1) % len(a)], b[(i + 1) % len(b)], b[i % len(b)]]; f = [v for j, v in enumerate(f) if v not in f[:j]]
                if len(f) > 2:
                    bm.faces.new(f)
    elif k == "extrude":
        outline(bm, rounded([[c * u for c in p] for p in s.points(s.a[1:])], (s.key("round", 0) or 0) * u), s.num(0) * u)
    elif k == "loft":
        rings = []
        for q in s.points():
            z, w, d, r = [c * u for c in (q + [q[1]] * 2)[:3]] + [(q[3] if len(q) > 3 else 0) * u]; r = min(max(r, 1e-4 * u), w / 2 * .9999, d / 2 * .9999); rings.append([p + Vector((0, 0, z)) for p in _rr(w, d, r)])
        skin(bm, rings)
    elif k == "sweep":
        r = s.num(0) * u; pts = path([[c * u for c in p] for p in s.points(s.a[1:])], s.key("smooth", 0)); f = s.vec(s.k["flat"][-1]) if "flat" in s.k else None
        sweep(bm, _rr(f[0] * u, f[1] * u, min(r, f[0] * u / 2 * .99, f[1] * u / 2 * .99)) if f else ring(segs or 16, r), pts)
    elif k == "text":
        bm.from_mesh(text_mesh(s, u))
    elif k == "land":
        land(bm, s, u)
    elif k in ("copy", "import"):
        if k == "copy":
            me = evaluated(find(s.a[0])); bm.from_mesh(me); bpy.data.meshes.remove(me)
        else:
            bm.from_mesh(load(s.a[0].strip('"')))
    else:
        raise Bad(f"unknown shape '{k}'. Shapes: box cyl tube sphere ico torus plane lathe extrude loft sweep land clay building text import copy asset scatter")
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7); bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if centred:
        lo, hi = box_of(v.co for v in bm.verts); bmesh.ops.translate(bm, verts=bm.verts, vec=-(lo + hi) / 2)
    me = bpy.data.meshes.new(k); bm.to_mesh(me); bm.free(); return me


def _rr(w, d, r, segs=8):
    """Rounded rectangle with a fixed number of points, so sections of different size can be joined."""
    out = []
    for cx, cy, a0 in ((w / 2 - r, d / 2 - r, 0), (-w / 2 + r, d / 2 - r, 90), (-w / 2 + r, -d / 2 + r, 180), (w / 2 - r, -d / 2 + r, 270)):
        out += [Vector((cx + r * math.cos(math.radians(a0 + 90 * k / segs)), cy + r * math.sin(math.radians(a0 + 90 * k / segs)), 0)) for k in range(segs + 1)]
    return out


def load(f):
    before = set(bpy.data.objects); e = f.lower().rsplit(".", 1)[-1]
    op = {"obj": bpy.ops.wm.obj_import, "stl": bpy.ops.wm.stl_import, "glb": bpy.ops.import_scene.gltf, "gltf": bpy.ops.import_scene.gltf, "fbx": getattr(bpy.ops.wm, "fbx_import", None) or bpy.ops.import_scene.fbx}.get(e)
    if not op:
        raise Bad("import reads obj, stl, glb, gltf and fbx")
    op(filepath=f); new = [o for o in bpy.data.objects if o not in before]; bm = bmesh.new(); bpy.context.view_layer.update()
    for o in new:
        if o.type == "MESH" and not any(c.name.startswith("glTF_not_exported") for c in o.users_collection):  # the reader's own helper ball
            t = o.data.copy(); t.transform(o.matrix_world); bm.from_mesh(t); bpy.data.meshes.remove(t)
    for o in new:
        bpy.data.objects.remove(o)
    me = bpy.data.meshes.new("import"); bm.to_mesh(me); bm.free(); return me


def box_of(pts):
    pts = list(pts); return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def evaluated(o, world=False):
    """The finished mesh of a part, modifiers included, whatever scene is open."""
    sc = next((s for s in bpy.data.scenes if o.name in s.objects), bpy.context.scene)
    if sc == bpy.context.scene:
        bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get()
    else:
        dg = sc.view_layers[0].depsgraph; dg.update()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    if world:
        me.transform(o.matrix_world)
        if o.matrix_world.determinant() < 0:
            me.flip_normals()
    return me


def evaluated_in(o, inv):
    """Finished mesh in the model's own space, with its materials."""
    me = evaluated(o, True); me.transform(inv); return me


# ---------- materials ----------
def rgb(h):
    h = h.strip('"').lstrip("#"); h = "".join(c * 2 for c in h) if len(h) == 3 else h
    try:
        v = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    except ValueError:
        raise Bad(f"'{h}' is not a colour like #c8452b") from None
    return (*[c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in v], 1)


KEYS = ("color", "color2", "metal", "rough", "bump", "scale", "glow", "alpha", "tex", "turn", "tip", "patch") + ageing.KEYS


def material(name, preset, keys, tag):
    """One of the presets with its keys, then its age on top."""
    odd = [k for k in keys if k not in KEYS]
    if odd:
        raise Bad(f"a material has no {', '.join(odd)}. Keys: {' '.join(KEYS)}")
    m = plain(name, preset, keys, tag); old = ageing.wanted(keys, lambda v: number(str(v), {}))
    if old:
        if not any(n.type == "BSDF_PRINCIPLED" for n in m.node_tree.nodes):
            raise Bad(f"{name}: this ready-made material is built in its own way and takes no age here; use a texture instead (kind texture in studio_library)")
        tint = {k[:-6]: keys[k].strip('"') for k in keys if k.endswith("_color")}; [rgb(c) for c in tint.values()]; ageing.add(m, old, tint)
        if "patch" in keys:
            m["kit patch"] = number(keys["patch"], {})
    return m


def plain(name, preset, keys, tag):
    num = lambda k, d: number(str(keys.get(k, d)), {}); tex = keys.get("tex", "").strip('"') or (preset if preset not in PRESETS and re.search(r"[_\dA-Z]", preset) else "")
    if tex and not re.search(r"[\\/:]", tex.split(" (")[0]):  # a name: from the libraries
        try:
            if library.info(tex)["kind"] == "material":
                return assets.ready(name, tex, tag)
            return assets.skin(name, tex, num("scale", 1), num("turn", 0), num("tip", 0), num("bump", 1), tag=tag)
        except library.Missing as e:
            raise Bad(str(e)) from None
    if preset not in PRESETS:
        raise Bad(f"no material called {preset}. Presets: {' '.join(PRESETS)}; or define it with `material {preset} plastic color=#...`")
    c1, c2, metal, rough, bump, grain, kind = PRESETS[preset]
    if "color" in keys:
        c1 = keys["color"]; r = rgb(c1); c2 = None
    a = rgb(c1); b = rgb(keys["color2"]) if "color2" in keys else rgb(c2) if c2 else (*[x * (.72 if kind == "wood" else .9) for x in a[:3]], 1)
    m = bpy.data.materials.new(f"{name}"); m["kit"] = tag; m.use_nodes = True; T = m.node_tree; N, L = T.nodes, T.links; p = next(n for n in N if n.type == "BSDF_PRINCIPLED"); p.location = (300, 0)

    def node(t, x, y, **kw):
        n = N.new(t); n.location = (x, y)
        for k, v in kw.items():
            setattr(n, k, v)
        return n
    P = p.inputs; P["Metallic"].default_value = num("metal", metal); P["Roughness"].default_value = num("rough", rough); P["Base Color"].default_value = a; m.diffuse_color = a; m.metallic, m.roughness = num("metal", metal), num("rough", rough)
    if "tex" in keys:
        textures(node, L, P, keys["tex"].strip('"'), num("scale", 1)); return m
    if preset == "glass":
        P["Transmission Weight"].default_value = 1
    if preset == "glass_dark":  # two panes mirror more than one surface does
        P["IOR"].default_value = 2.0
    if preset == "emit" or "glow" in keys:
        P["Emission Color"].default_value = a; P["Emission Strength"].default_value = num("glow", 5)
    if "alpha" in keys:
        P["Alpha"].default_value = num("alpha", 1)
    bump = num("bump", bump)
    if bump <= 0 and a == b:
        return m
    co, mp = node("ShaderNodeTexCoord", -900, 0), node("ShaderNodeMapping", -720, 0); L.new(co.outputs["Object"], mp.inputs["Vector"]); s = num("scale", grain)
    mp.inputs["Scale"].default_value = {"wood": (s, s * .12, s), "lines": (s * .04, s, s)}.get(kind, (s, s, s))
    if kind == "cells":
        g = node("ShaderNodeTexVoronoi", -520, 0); g.feature = "SMOOTH_F1"; out = g.outputs["Distance"]
    elif kind == "weave":
        g = node("ShaderNodeTexWave", -520, 60); g2 = node("ShaderNodeTexWave", -520, -200, bands_direction="Y"); mx = node("ShaderNodeMath", -330, -60, operation="MULTIPLY"); L.new(mp.outputs[0], g2.inputs["Vector"]); L.new(g.outputs["Fac"], mx.inputs[0]); L.new(g2.outputs["Fac"], mx.inputs[1]); out = mx.outputs[0]
    else:
        g = node("ShaderNodeTexNoise", -520, 0); g.inputs["Detail"].default_value = 6; out = g.outputs[0]
        if kind == "wood":
            g.inputs["Distortion"].default_value = 1.4
    L.new(mp.outputs[0], g.inputs["Vector"])
    ramp = node("ShaderNodeValToRGB", -150, 200); ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = b, a; ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = .32, .68; L.new(out, ramp.inputs[0]); L.new(ramp.outputs[0], P["Base Color"])
    mr = node("ShaderNodeMapRange", -150, -60); r = num("rough", rough); mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = max(0, r - .07), min(1, r + .07); L.new(out, mr.inputs["Value"]); L.new(mr.outputs[0], P["Roughness"])
    if bump > 0:
        bp = node("ShaderNodeBump", 60, -260); bp.inputs["Strength"].default_value = min(1, bump * 2); bp.inputs["Distance"].default_value = .004 / max(1, s / 20); L.new(out, bp.inputs["Height"]); L.new(bp.outputs[0], P["Normal"])
    return m


def textures(node, L, P, folder, scale):
    """A folder with a PBR set (…_basecolor, _roughness, _metallic, _normal…): wrapped from three sides, so it needs no UVs."""
    import os
    files = [f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".exr", ".tga"))]
    pick = lambda *w: next((os.path.join(folder, f) for x in w for f in files if re.search(rf"(^|[_\-. ]){x}([_\-. ]|\d*k?\.|$)", f, re.I)), None)
    co, mp = node("ShaderNodeTexCoord", -900, 0), node("ShaderNodeMapping", -720, 0); L.new(co.outputs["Object"], mp.inputs["Vector"]); mp.inputs["Scale"].default_value = (scale,) * 3; got = 0
    for i, (sock, ws, colour) in enumerate((("Base Color", ("basecolor", "base_color", "albedo", "diffuse", "diff", "color", "col"), True), ("Roughness", ("roughness", "rough", "rgh"), False), ("Metallic", ("metallic", "metalness", "metal"), False), ("Normal", ("normalgl", "nor_gl", "normal", "nor", "nrm"), False))):
        f = pick(*ws)
        if not f:
            continue
        t = node("ShaderNodeTexImage", -450, 300 - 280 * i, projection="BOX", projection_blend=.25); t.image = bpy.data.images.load(f, check_existing=True); got += 1; L.new(mp.outputs[0], t.inputs[0])
        if not colour:
            t.image.colorspace_settings.name = "Non-Color"
        if sock == "Normal":
            n = node("ShaderNodeNormalMap", -120, 300 - 280 * i); L.new(t.outputs[0], n.inputs["Color"]); L.new(n.outputs[0], P["Normal"])
        else:
            L.new(t.outputs[0], P[sock])
    if not got:
        raise Bad(f"no texture set found in {folder}")


# ---------- building ----------
def smooth_group():
    """A tiny node group: smooth shading, except across edges sharper than the angle. Works after any modifier."""
    g = bpy.data.node_groups.get("Kit smooth")
    if g:
        return g
    g = bpy.data.node_groups.new("Kit smooth", "GeometryNodeTree"); g.is_modifier = True; I = g.interface
    I.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"); I.new_socket("Angle", in_out="INPUT", socket_type="NodeSocketFloat"); I.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = g.nodes, g.links; a, b = N.new("NodeGroupInput"), N.new("NodeGroupOutput"); face, edge = N.new("GeometryNodeSetShadeSmooth"), N.new("GeometryNodeSetShadeSmooth"); face.domain, edge.domain = "FACE", "EDGE"
    ea, cmp = N.new("GeometryNodeInputMeshEdgeAngle"), N.new("ShaderNodeMath"); cmp.operation = "LESS_THAN"; L.new(ea.outputs[0], cmp.inputs[0]); L.new(a.outputs[1], cmp.inputs[1]); L.new(a.outputs[0], face.inputs[0]); L.new(face.outputs[0], edge.inputs[0])
    L.new(cmp.outputs[0], next(s for s in edge.inputs if "Smooth" in s.name)); L.new(edge.outputs[0], b.inputs[0]); 
    for i, n in enumerate((a, ea, cmp, face, edge, b)):
        n.location = (i * 180, 0)
    return g


class Build:
    def __init__(self, p):
        self.p, self.u, self.tag = p, p["unit"], p["model"]; self.mats, self.parts, self.used = {}, {}, set()
        old = bpy.data.collections.get(self.tag)
        if old and old.get("kit") != self.tag:
            raise Bad(f"this file already has a collection called {self.tag} that was not made here; use another model name")
        self.old = old

    def clear(self):
        if self.old:
            for o in list(self.old.all_objects):
                d = o.data; bpy.data.objects.remove(o)
                if d and d.users == 0 and d.id_type == "MESH":
                    bpy.data.meshes.remove(d)
            for c in list(self.old.children_recursive):
                bpy.data.collections.remove(c)
            bpy.data.collections.remove(self.old)
        for m in [m for m in bpy.data.materials if m.get("kit") == self.tag]:
            bpy.data.materials.remove(m)

    def run(self):
        home = None
        if self.old:  # the user may have moved the whole model: keep that
            bpy.context.view_layer.update()
            r = next((o for o in self.old.objects if o.get("kit root")), None); home = r.matrix_world.copy() if r else None
        self.clear(); self.col = bpy.data.collections.new(self.tag); self.col["kit"] = self.tag; self.col["kit lines"] = "\n".join(l for _, l in self.p["lines"]); bpy.context.scene.collection.children.link(self.col)
        self.root = bpy.data.objects.new(self.tag + " root", None); self.root["kit root"] = 1; self.root.empty_display_size = .05; self.col.objects.link(self.root); self.tools = bpy.data.collections.new(self.tag + " helpers"); self.col.children.link(self.tools)
        for name, is_group, steps, line in self.p["parts"]:
            try:
                self.group(name, steps) if is_group else self.part(name, steps)
            except Bad as e:
                raise Bad(f"line {line} ({name}): {e}") from None
        if home:
            self.root.matrix_world = home
        for o in self.tools.objects:
            o.hide_render = True; o.hide_viewport = True
        bpy.context.view_layer.update(); old = [m for m in self.mats.values() if m.get("kit aged")]
        if old:  # patches of dirt and rust in proportion to the whole thing
            lo, hi = self.corners(self.root); big = (hi - lo).length / 1.7; [ageing.size(m, m["kit patch"] * self.u if "kit patch" in m else big) for m in old]
            for o in [o for o in self.col.objects if o.type == "MESH" and ageing.aged(o)]:
                me = evaluated(o); ageing.thin(o, me, next(m.get("kit patch", 0) * self.u for m in old if m.name in o.data.materials) or big); bpy.data.meshes.remove(me)
        for m in [m for n, m in self.mats.items() if n not in self.used]:
            bpy.data.materials.remove(m)

    def new(self, name, data, col=None):
        o = bpy.data.objects.new(name, data); (col or self.col).objects.link(o); o.parent = self.root; o["kit"] = self.tag; return o

    def find(self, n):
        if n not in self.parts:
            raise Bad(f"no part called {n} above this line")
        return self.parts[n]

    def mat(self, n):
        if n not in self.mats:
            pre, keys = self.p["materials"].get(n, (n.lower(), {})); self.mats[n] = material(n, pre, keys, self.tag)
        self.used.add(n); return self.mats[n]

    def corners(self, o):
        if o.instance_collection:
            bpy.context.view_layer.update(); lo, hi = assets.box(o.instance_collection); M = self.root.matrix_world.inverted() @ o.matrix_world; return box_of(M @ Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z))
        bpy.context.view_layer.update(); obs = [o] if o.type == "MESH" else [c for c in o.children_recursive if c.type == "MESH"]; dg = bpy.context.evaluated_depsgraph_get(); inv = self.root.matrix_world.inverted()
        return box_of(inv @ c.matrix_world @ v.co for c in obs for v in c.evaluated_get(dg).data.vertices)

    def place(self, o, s):
        u, k = self.u, s.name
        if k == "at":
            v = s.nums(); o.location = o.location + Vector([x * u for x in (v + [0, 0, 0])[:3]])
        elif k == "rot":
            o.rotation_euler = [math.radians(x) for x in (s.nums() + [0, 0, 0])[:3]]
        elif k == "scale":
            v = s.nums(); o.scale = v * 3 if len(v) == 1 else v[:3]
        elif k == "on":
            hi = self.corners(self.find(s.a[0]))[1]; lo = self.corners(o)[0]; o.location.z += hi.z - lo.z + s.num(1, 0) * u
        else:
            return False
        return True

    def other(self, s, o, label):
        """The second part of a cut, add or keep: a named part, or a shape given on the spot (at several places if asked)."""
        first = s.a[0].lower() if s.a else ""
        if first in self.parts or (s.a and s.a[0] in self.parts):
            t = self.parts[s.a[0]]
            if s.key("hide", 1):
                t.hide_render = True; t.hide_viewport = True; t["kit helper"] = 1
            return t
        q = Step(" ".join(s.a), s.names); q.k = {k: v for k, v in s.k.items() if k not in ("at", "rot", "hide")}; one = shape(q, self.u, self.find, centred=True); bm = bmesh.new()
        R = Matrix.Identity(4)
        if "rot" in s.k:
            from mathutils import Euler
            R = Euler([math.radians(x) for x in s.vec(s.k["rot"][-1])]).to_matrix().to_4x4()
        for a in s.k.get("at", ["0,0,0"]):
            t = one.copy(); t.transform(Matrix.Translation(Vector([x * self.u for x in (s.vec(a) + [0, 0, 0])[:3]])) @ R); bm.from_mesh(t); bpy.data.meshes.remove(t)
        me = bpy.data.meshes.new(label); bm.to_mesh(me); bm.free(); bpy.data.meshes.remove(one); t = self.new(label, me, self.tools); t.display_type = "WIRE"; t["kit helper"] = 1; t.parent = o; return t

    def scattered(self, name, s):
        if "on" not in s.a or len(s.a) < 3:
            raise Bad("scatter wants: scatter part part.. on part")
        i = s.a.index("on"); ground = self.find(s.a[i + 1]); things, k, u = [], s.key, self.u; lengths = {x: k(x) * u for x in ("gap", "sink", "clump") if x in s.k}; n = k("count", 100)
        odd = [x for x in s.k if x not in ("count", "density", "size", "slope", "gap", "tilt", "follow", "sink", "patchy", "clump", "seed")]
        if odd:
            raise Bad(f"scatter has no {', '.join(odd)}")
        if ground.type != "MESH":
            raise Bad(f"{s.a[i + 1]} is a group: scatter on one part")
        if n > 500000:
            raise Bad("half a million copies at most")
        bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get()
        for x in s.a[:i]:
            t = self.find(x)
            if t.instance_collection:  # a library thing: all its variants, unless one was asked for
                M = t.matrix_basis.to_3x3().to_4x4(); every = [t.instance_collection] if t.get("kit variant") else assets.bring(t["library"])
                things += [[(c, None if M == Matrix.Identity(4) else M)] for c in every]; t.hide_render = True; t.hide_viewport = True; t["kit helper"] = 1; continue
            mesh = [t] if t.type == "MESH" else [c for c in t.children_recursive if c.type == "MESH" and not c.get("kit helper")]; turned = t.matrix_basis.to_3x3().to_4x4(); base = turned @ t.matrix_world.inverted(); fit = [(c, base @ c.matrix_world) for c in mesh]
            low = min((M @ v.co).z for c, M in fit for v in c.evaluated_get(dg).data.vertices); things.append([(c, Matrix.Translation((0, 0, -low)) @ M) for c, M in fit])  # as modelled, standing on its lowest point
            for c in mesh:
                c.hide_render = True; c.hide_viewport = True; c["kit helper"] = 1
        o = self.new(name, bpy.data.meshes.new(name)); spread.scatter(name, ground, things, count=n, density=k("density", 0), size=s.vec(s.k["size"][-1]) if "size" in s.k else (.8, 1.2), slope=k("slope", 60), tilt=k("tilt", 0), follow=k("follow", 0), patchy=k("patchy", 0), seed=int(k("seed", 0)), onto=o, **lengths); o["kit copies"] = 1
        for m in dict.fromkeys(m for one in things for c, _ in one if isinstance(c, bpy.types.Object) for m in c.data.materials):
            o.data.materials.append(m)
        return o

    def placed(self, name, steps):
        """A library thing: one empty that shows it."""
        s = steps[0]; v = s.k.get("variant", [None])[-1]
        try:
            o = assets.part(name, s.a[0].strip('"') if s.a else "", v, self.col)
        except library.Missing as e:
            raise Bad(str(e)) from None
        o.parent = self.root; o["kit"] = self.tag; o["library"] = o.instance_collection["library"]; more = []
        if v:
            o["kit variant"] = v
        self.parts[name] = o
        for q in steps[1:]:
            if self.place(o, q):
                continue
            if q.name == "hide":
                o.hide_render = True; o.hide_viewport = True; o["kit helper"] = 1
            elif q.name in ("array", "radial"):
                n = int(q.num(0))
                for i in range(1, n):
                    T = Matrix.Rotation(2 * math.pi * i / n, 4, q.k.get("axis", ["z"])[-1].upper()) if q.name == "radial" else Matrix.Translation(Vector([q.num(j, 0) * self.u * i for j in (1, 2, 3)])); d = o.copy(); self.col.objects.link(d); d.matrix_basis = T @ o.matrix_basis; more.append(d)
            else:
                raise Bad(f"a library thing knows at, rot, scale, on, array, radial and hide, not '{q.name}'")

    def built(self, name, steps):
        s, u, o = steps[0], self.u, {}
        odd = [k for k in s.k if k not in building.KEYS]
        if odd:
            raise Bad(f"a building has no {', '.join(odd)}. It knows {' '.join(building.KEYS)}")
        for k in s.k:
            v = s.k[k][-1]; o[k] = "/".join(",".join(str(c * u) for c in s.vec(q)) for q in v.split("/")) if k == "plan" and "," in v else v if k in ("style", "roof", "plan") else s.key(k) * (u if k in ("storey", "bay") else 1)
        try:
            made = building.make(s.num(0) * u, s.num(1) * u, **{k: int(v) if k in ("floors", "seed", "chimney", "shop", "door") else v for k, v in o.items()}).meshes()
        except ValueError as e:
            raise Bad(str(e)) from None
        for role, me in made.items():
            q = self.new(f"{name}.{role}", me); q["kit sheet"] = 1; self.parts[q.name] = q; given = next((n for n in (f"{name}.{role}", role) if n in self.p["materials"]), None)
            if not given:  # what such a thing usually is
                given = f"{name}.{role}"; d = Step(building.DRESS[role], {}); self.p["materials"][given] = (d.name, {a: b[-1] for a, b in d.k.items()})
            me.materials.append(self.mat(given))
            if role in ("trim", "frame"):
                m = q.modifiers.new("edges", "BEVEL"); m.width, m.segments, m.limit_method = .008, 1, "ANGLE"
        steps[0].members = [f"{name}.{r}" for r in made]; self.group(name, steps)

    def clayed(self, steps):
        """The clay words of a part -> its mesh, and how many steps they were."""
        u, first = self.u, steps[0]; todo = []
        for s in steps[1:]:
            if s.name not in clay.WORDS:
                break
            todo.append(s)
        if not todo or todo[0].name not in ("ball", "egg", "limb", "block", "ring"):
            raise Bad("clay starts with a shape: ball, egg, limb, block or ring")
        melt0 = first.key("melt"); p3 = lambda s, t: [c * u for c in s.vec(t)]

        def shape_of(k, a, s):
            try:
                if k == "ball":
                    return clay.ball(p3(s, a[0]), number(a[1], s.names) * u)
                if k == "egg":
                    return clay.egg(p3(s, a[0]), p3(s, a[1]), s.vec(s.k["rot"][-1]) if "rot" in s.k else (0, 0, 0))
                if k == "limb":
                    r = p3(s, a[0]); return clay.limb(r if len(r) > 1 else r * 2, [p3(s, q) for q in a[1:]])
                if k == "block":
                    return clay.block(p3(s, a[0]), p3(s, a[1]), (s.key("soft", 0) or 0) * u, s.vec(s.k["rot"][-1]) if "rot" in s.k else (0, 0, 0))
                if k == "ring":
                    return clay.ring(p3(s, a[0]), number(a[1], s.names) * u, number(a[2], s.names) * u, s.k.get("axis", ["z"])[-1])
            except IndexError:
                raise Bad(f"{k} needs more: see the help") from None
            raise Bad(f"no clay shape {k}")
        plain_ = [(s, shape_of(s.name, s.a, s)) for s in todo if s.name in ("ball", "egg", "limb", "block", "ring")]; every = [q for s, q in plain_] + [clay.flip(q) for s, q in plain_ if s.key("both")]; lo, hi = np.min([q[1] for q in every], 0), np.max([q[2] for q in every], 0); size = float((hi - lo).max()); C = clay.Clay(lo - size * .04, hi + size * .04, min(320, first.key("detail", 100))); melt0 = size * .03 if melt0 is None else melt0 * u; after = []
        for s in todo:
            m = s.key("melt"); m = melt0 if m is None else m * u; sides = (False, True) if s.key("both") else (False,)
            if s.name in ("ball", "egg", "limb", "block", "ring", "dig"):
                k, a = (s.a[0], s.a[1:]) if s.name == "dig" else (s.name, s.a); q = shape_of(k, a, s); [C.put(clay.flip(q) if f else q, s.name == "dig", m) for f in sides]
            elif s.name == "slice":
                C.slice(p3(s, s.a[0]), s.vec(s.a[1]), m * .3)
            elif s.name in ("ridge", "crease"):
                h, w = s.num(0) * u, s.num(1) * u
                for f in sides:
                    C.line(h if s.name == "ridge" else -h, w, [[-c[0], *c[1:]] if f else c for c in (p3(s, q) for q in s.a[2:])], w * .35)
            elif s.name == "gyroid":
                C.gyroid(s.num(0) * u, s.num(1) * u)
            else:
                after.append(s)
        try:
            me = C.mesh("clay"); clay.relax(me)
            for s in after:
                clay.relax(me, int(s.num(0, 4))) if s.name == "relax" else clay.grain(me, s.num(0) * u, s.num(1) * u, s.k.get("kind", ["rough"])[-1], int(s.key("seed", 0) or 0))
        except ValueError as e:
            raise Bad(str(e)) from None
        return me, len(todo)

    def part(self, name, steps):
        if steps[0].name == "building":
            return self.built(name, steps)
        if steps[0].name == "asset":
            return self.placed(name, steps)
        if steps[0].name == "scatter":
            self.parts[name] = self.scattered(name, steps[0])
            if len(steps) > 1:
                raise Bad("scatter takes no steps; change the parts it scatters")
            return
        if steps[0].name == "clay":
            me, used = self.clayed(steps); steps = [steps[0], *steps[1 + used:]]
        else:
            me = shape(steps[0], self.u, self.find)
        o = self.new(name, me); self.parts[name] = o; u, angle, matted = self.u, 35, False
        if steps[0].name == "copy":
            src = self.find(steps[0].a[0]); o.matrix_local = src.matrix_local.copy(); [o.data.materials.append(m) for m in src.data.materials]; matted = bool(src.data.materials)
        for i, s in enumerate(steps[1:], 1):
            k = s.name; add = lambda t, n=None: o.modifiers.new(n or k, t)
            if self.place(o, s):
                pass
            elif k == "bevel":
                m = add("BEVEL"); m.width, m.segments, m.limit_method, m.angle_limit = s.num(0) * u, int(s.key("segs", s.num(1, 3))), "ANGLE", math.radians(s.key("angle", 30)); m.use_clamp_overlap = True; m.miter_outer = "MITER_ARC"
            elif k == "subsurf":
                m = add("SUBSURF"); m.levels = m.render_levels = int(s.num(0, 2))
            elif k == "shell":
                m = add("SOLIDIFY"); m.thickness, m.offset = abs(s.num(0)) * u, -1 if s.num(0) > 0 else 1; m.use_even_offset = True; m.use_quality_normals = True
            elif k in ("cut", "add", "keep"):
                m = add("BOOLEAN"); m.operation = {"cut": "DIFFERENCE", "add": "UNION", "keep": "INTERSECT"}[k]; m.solver = "EXACT"; m.object = self.other(s, o, f"{name} {k} {i}")
            elif k == "panel":
                self.panel(o, s, i)
            elif k == "mirror":
                m = add("MIRROR"); m.use_axis = [a in "".join(s.a).lower() for a in "xyz"]; m.mirror_object = self.root; m.use_clip = False; m.use_mirror_merge = True; m.merge_threshold = 1e-5
            elif k == "array":
                m = add("ARRAY"); m.count = int(s.num(0)); m.use_relative_offset, m.use_constant_offset = False, True; m.constant_offset_displace = [s.num(j, 0) * u for j in (1, 2, 3)]
            elif k == "radial":
                n = int(s.num(0)); e = self.new(f"{name} turn", None, self.tools); bpy.context.view_layer.update(); e.matrix_local = Matrix.Rotation(2 * math.pi / n, 4, s.k.get("axis", ["z"])[-1].upper()) @ o.matrix_basis
                m = add("ARRAY"); m.count = n; m.use_relative_offset, m.use_object_offset, m.offset_object = False, True, e
                if any(x.name in ("at", "rot", "on", "scale") for x in steps[i + 1:]):
                    raise Bad("put at, rot, on and scale before radial")
            elif k in ("twist", "bend", "taper"):
                m = add("SIMPLE_DEFORM"); m.deform_method = k.upper(); ax = (s.a[1] if len(s.a) > 1 else s.k.get("axis", ["z"])[-1]).upper(); m.deform_axis = ax
                if k == "taper":
                    m.factor = s.num(0)
                else:
                    m.angle = math.radians(s.num(0))
            elif k == "noise":
                t = bpy.data.textures.new(f"{name} noise", "CLOUDS"); t.noise_scale = s.num(1, 10) * u; m = add("DISPLACE"); m.texture, m.strength, m.mid_level, m.texture_coords = t, s.num(0) * u, .5, "LOCAL"
            elif k in ("smooth", "flat"):
                angle = s.num(0, 35) if k == "smooth" else None
            elif k == "mat":
                o.data.materials.clear(); o.data.materials.append(self.mat(s.a[0])); matted = True
            elif k == "hide":
                o.hide_render = True; o.hide_viewport = True; o["kit helper"] = 1
            else:
                raise Bad(f"unknown step '{k}'. Steps: at rot scale on bevel subsurf shell cut add keep panel mirror array radial twist bend taper noise smooth flat mat hide")
        if angle is not None:
            m = o.modifiers.new("smooth", "NODES"); m.node_group = smooth_group(); knob(m, "Angle", math.radians(angle))
        if not matted:
            o.data.materials.append(self.mat("plastic") if "plastic" not in self.p["materials"] else self.mat("plastic"))

    def panel(self, o, s, i):
        """Insets one side of the plain shape and pushes it in (or out, with a minus)."""
        if len(o.modifiers):
            raise Bad("put panel first, before bevel and other steps")
        d = {"top": (0, 0, 1), "bottom": (0, 0, -1), "front": (0, -1, 0), "back": (0, 1, 0), "left": (-1, 0, 0), "right": (1, 0, 0)}.get(s.a[0])
        if not d:
            raise Bad("panel wants top, bottom, front, back, left or right")
        bm = bmesh.new(); bm.from_mesh(o.data); bm.normal_update(); best = max((x.normal.dot(Vector(d)) for x in bm.faces), default=0); f = [x for x in bm.faces if x.normal.dot(Vector(d)) > max(.95, best - 5e-4)]  # the flat side only, not the start of a rounded corner
        if not f:
            raise Bad(f"nothing faces {s.a[0]}")
        bmesh.ops.inset_region(bm, faces=f, thickness=number(s.a[1], s.names) * self.u, use_even_offset=True); r = bmesh.ops.inset_region(bm, faces=f, thickness=1e-6, use_even_offset=True); depth = number(s.a[2], s.names) * self.u
        bmesh.ops.translate(bm, verts=list({v for x in f for v in x.verts}), vec=Vector(d) * -depth); bm.to_mesh(o.data); bm.free()

    def group(self, name, steps):
        e = self.new(name, None); e.empty_display_size = .03; self.parts[name] = e; mem = [self.find(n) for n in steps[0].members]; bpy.context.view_layer.update()  # or the last step of each member would be forgotten
        for o in mem:
            m = o.matrix_local.copy(); o.parent = e; o.matrix_local = m
        for s in steps[1:]:
            if self.place(e, s):
                continue
            if s.name not in ("copies", "radial"):
                raise Bad(f"a group knows at, rot, scale, on, copies and radial, not '{s.name}'")
            n = int(s.num(0)); base = e.matrix_basis.copy()
            for i in range(1, n):
                T = Matrix.Rotation(2 * math.pi * i / n, 4, s.k.get("axis", ["z"])[-1].upper()) if s.name == "radial" else Matrix.Translation(Vector([s.num(j, 0) * self.u * i for j in (1, 2, 3)])); c = self.new(f"{name} {i + 1}", None); c.empty_display_size = .03; c.matrix_basis = T @ base
                for o in mem:
                    self.twin(o, c)

    def twin(self, o, parent):
        d = o.copy(); (self.tools if o.name in self.tools.objects else self.col).objects.link(d); d.parent = parent; d.matrix_basis = o.matrix_basis.copy()
        for c in o.children:
            if not c.get("kit helper"):
                self.twin(c, d)
        return d


def build(text):
    p = parse(text); b = Build(p); before = b.old["kit lines"] if b.old else None
    try:
        b.run()
    except Exception:  # a mistake never costs the user the model: put back what was there, or leave nothing half made
        c = Build(p)
        if before:
            Build(parse(before)).run()
        else:
            c.clear()
        raise
    return check(p["model"])


def edit(name, lines):
    c = bpy.data.collections.get(name)
    if not c or not c.get("kit lines"):
        raise Bad(f"no model called {name} made here. In this file: " + (", ".join(models()) or "none"))
    return build(merge(c["kit lines"], lines))


def models():
    return [c.name for c in bpy.data.collections if c.get("kit lines")]


def lines(name):
    return bpy.data.collections[name]["kit lines"]


def visible(name):
    c = bpy.data.collections.get(name)
    if not c:
        raise Bad(f"no model called {name}. In this file: " + (", ".join(models()) or "none"))
    return [o for o in c.all_objects if (o.type == "MESH" or o.instance_collection) and not o.hide_render and not o.get("kit helper")]


def light(o):
    """Copies that share their mesh (a library thing, a scatter): shown, never turned into mesh."""
    return bool(o.instance_collection or o.get("kit copies"))


def stand_in(o):
    """The finished part as an object of its own, for a picture: light things stay light."""
    if light(o):
        n = o.copy(); n.parent = None; n.matrix_world = o.matrix_world.copy(); n.hide_viewport = n.hide_render = False
    else:
        n = bpy.data.objects.new("shot " + o.name, evaluated(o, True))
    return n


def copies(o):
    """How many things it shows, and their triangles together."""
    if o.instance_collection:
        return 1, assets.tris(o.instance_collection)
    n = t = 0
    for i in bpy.context.evaluated_depsgraph_get().object_instances:
        if i.is_instance and i.parent and i.parent.original == o and i.object.type == "MESH":
            n += 1; t += len(i.object.data.loops) - 2 * len(i.object.data.polygons)
    return n, t


# ---------- checking ----------
def house(n):
    """The building a part belongs to: its own parts are made to fit."""
    o = bpy.data.objects.get(n); return (n.split(".")[0], o.parent) if o and o.get("kit sheet") else None


def flicker(trees):
    """Two parts with a face in exactly the same place, looking the same way: they fight for every pixel and flicker when anything moves."""
    out, floor = [], min((x[2].z for x in trees), default=0)
    for i, (n, t, lo, hi, _) in enumerate(trees):
        for m, t2, lo2, hi2, _ in trees[i + 1:]:
            if house(n) and house(n) == house(m) or any(bpy.data.objects.get(x) and bpy.data.objects[x].instance_collection for x in (n, m)):  # its box is not its shape
                continue
            if any(lo[k] > hi2[k] + 1e-5 or lo2[k] > hi[k] + 1e-5 for k in range(3)):
                continue
            hit = 0
            for a, b in ((t, t2), (t2, t)):
                for pts, nor in a.faces[:4000]:
                    mid = sum(pts, Vector()) / len(pts)
                    if nor.z < -.99 and mid.z < floor + 1e-5:  # the underside it stands on: nobody sees it
                        continue
                    for q in [mid] + [mid.lerp(p, .8) for p in pts[:8]]:
                        r = b.tree.find_nearest(q, 2e-5)
                        if r[0] is not None and r[1].dot(nor) > .9995 and b.inside(r[2], q):
                            hit += 1; break
            if hit:
                out.append(f"{n} and {m} have faces in the same place ({hit}): they will flicker; move one by a hair or let it stick out")
    return out[:6]


class Faces:
    """A finished part, ready to be asked what is near a point."""

    def __init__(self, bm):
        from mathutils.bvhtree import BVHTree
        self.tree = BVHTree.FromBMesh(bm); self.faces = sorted((([v.co.copy() for v in f.verts], f.normal.copy()) for f in bm.faces if f.calc_area() > 1e-8), key=lambda x: -len(x[0])); bm.faces.ensure_lookup_table(); self.outlines = [[v.co.copy() for v in f.verts] if f.calc_area() > 1e-8 else None for f in bm.faces]

    def inside(self, i, q):
        """Really within the face, not just at its border."""
        P = self.outlines[i]
        if not P:
            return False
        d = min(((a + (b - a) * max(0, min(1, (q - a).dot(b - a) / max((b - a).length_squared, 1e-18)))) - q).length for a, b in zip(P, P[1:] + P[:1])); return d > 1e-5

    def __getattr__(self, k):
        return getattr(self.tree, k)


def check(name):
    """Facts a modeller would look for. Small lists; empty when all is well."""
    obs = visible(name); rows, trees, tris, bad = {}, [], 0, []; root = next(o for o in bpy.data.collections[name].objects if o.get("kit root")); inv = root.matrix_world.inverted(); all_pts = []; shown = {}
    for o in obs:
        if light(o):
            n, t = copies(o); shown[o.name] = f"{n} copies, {t:,} triangles shown, all sharing" if o.get("kit copies") else f"{t:,} triangles, in its own file"
            if o.instance_collection:  # a box in its place for what touches what
                lo, hi = assets.box(o.instance_collection); M = inv @ o.matrix_world; bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1, matrix=M @ Matrix.Translation((lo + hi) / 2) @ Matrix.Diagonal((*(hi - lo), 1))); bm.normal_update(); lo, hi = box_of(v.co for v in bm.verts); all_pts += [lo, hi]; rows[o.name] = {"size": [round(x, 4) for x in hi - lo]}; trees.append((o.name, Faces(bm), lo, hi, [v.co.copy() for v in bm.verts])); bm.free()
            continue
        me = evaluated(o, True); me.transform(inv); bm = bmesh.new(); bm.from_mesh(me); bm.normal_update()
        if not bm.verts:
            bad.append(f"{o.name}: nothing left after its steps"); bm.free(); bpy.data.meshes.remove(me); continue
        t = sum(len(f.verts) - 2 for f in bm.faces); tris += t; lo, hi = box_of(v.co for v in bm.verts); all_pts += [lo, hi]
        open_, multi = sum(e.is_boundary for e in bm.edges), sum(len(e.link_faces) > 2 for e in bm.edges); loose = sum(not v.link_faces for v in bm.verts); thin = sum(f.calc_area() < 1e-12 for f in bm.faces); say = []
        if open_ and not o.get("kit sheet"):
            say.append(f"{open_} open edges (not a closed solid)")
        if multi and not o.get("kit sheet"):
            say.append(f"{multi} edges with more than two faces")
        if loose:
            say.append(f"{loose} loose points")
        if thin:
            say.append(f"{thin} faces without area")
        if not open_ and not o.get("kit sheet") and bm.calc_volume(signed=True) < 0:
            say.append("inside out")
        if say:
            bad.append(f"{o.name}: " + ", ".join(say))
        rows[o.name] = {"size": [round(x, 4) for x in hi - lo], "tris": t}; trees.append((o.name, Faces(bm), lo, hi, [v.co.copy() for v in bm.verts][::max(1, len(bm.verts) // 200)])); bm.free(); bpy.data.meshes.remove(me)
    gap = .0015
    touch = {n: set() for n, *_ in trees}
    for i, (n, t, lo, hi, vs) in enumerate(trees):
        for m, t2, lo2, hi2, vs2 in trees[i + 1:]:
            if all(lo[k] - gap <= hi2[k] and lo2[k] - gap <= hi[k] for k in range(3)):
                near = (house(n) and house(n) == house(m)) or bool(t.overlap(t2.tree)) or any((q := t2.find_nearest(v, gap))[0] is not None for v in vs) or any(t.find_nearest(v, gap)[0] is not None for v in vs2)
                if near or all(lo[k] >= lo2[k] and hi[k] <= hi2[k] for k in range(3)) or all(lo2[k] >= lo[k] and hi2[k] <= hi[k] for k in range(3)):
                    touch[n].add(m); touch[m].add(n)
    bad += flicker(trees)
    left, islands = set(touch), []
    while left:
        st, seen = [left.pop()], set()
        while st:
            x = st.pop(); seen.add(x); st += [y for y in touch[x] if y not in seen]
        left -= seen; islands.append(sorted(seen))
    if len(islands) > 1:
        islands.sort(key=len, reverse=True); bad.append("floating, touching nothing else: " + "; ".join(" + ".join(i[:4]) for i in islands[1:6]))
    out = {"model": name, "parts": len(rows), "tris": tris}
    if shown:
        out["light_copies"] = shown
    if all_pts:
        lo, hi = box_of(all_pts); out["size_m"] = [round(x, 4) for x in hi - lo]; out["lowest_m"] = round(lo.z, 4)
    if bad:
        out["look_at"] = bad
    if len(rows) <= 40:
        out["part_sizes_m"] = {k: v["size"] for k, v in rows.items()}
    return out
