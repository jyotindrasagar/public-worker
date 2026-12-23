"""A building from one line, made the way real ones are: storeys, bays, openings with depth, frames, glass, sills, a base, bands, a cornice and a roof.

    house = building 12 9 floors=4 storey=3.1 bay=2.4 roof=gable shop=1 balcony=.3 seed=3 | at 20 0 0

It becomes a group of ordinary parts (house.wall, house.trim, house.frame, house.glass, house.lamp, house.door, house.roof, house.metal), each with its own material:
`material house.wall plaster tex=brick_wall_006 moss=.4` dresses one house, `material wall ...` every house. plan=L or U or a list of corners (x,y/x,y/...) instead of a rectangle."""

import math
import random

import bmesh
from mathutils import Matrix, Vector

STYLES = {  # window width and height as part of the bay and storey, sill height, frame bars (across, up), base, bands, cornice, arch
    "city": dict(ww=.48, wh=.60, sill=.24, bars=(2, 2), base=.45, band=.10, cornice=.35, reveal=.18), "brick": dict(ww=.44, wh=.56, sill=.27, bars=(2, 3), base=.30, band=.0, cornice=.22, reveal=.14),
    "modern": dict(ww=.82, wh=.80, sill=.08, bars=(2, 1), base=.0, band=.0, cornice=.06, reveal=.10), "plain": dict(ww=.42, wh=.48, sill=.30, bars=(2, 1), base=.25, band=.0, cornice=.12, reveal=.12),
    "industrial": dict(ww=.72, wh=.66, sill=.22, bars=(5, 4), base=.50, band=.16, cornice=.28, reveal=.22), "house": dict(ww=.46, wh=.46, sill=.32, bars=(2, 2), base=.25, band=.0, cornice=.0, reveal=.12)}
ROOFS = ("flat", "gable", "hip", "shed", "none")
DRESS = {"wall": "concrete", "trim": "stone", "frame": "paint color=#d9d6cf rough=.5", "glass": "glass_dark", "door": "darkwood", "roof": "ceramic color=#6b3f33 rough=.8", "roof_flat": "rubber color=#3a3a3b", "metal": "iron", "lamp": "emit color=#ffb866 glow=.9"}
KEYS = ("floors", "storey", "bay", "style", "roof", "pitch", "shop", "balcony", "lit", "plan", "seed", "door", "chimney")


class Parts:
    """One mesh per role; what repeats is made once and put in every place."""

    def __init__(self):
        self.one, self.many = {}, {}

    def meshes(self):
        """-> {role: mesh}"""
        import bpy
        for (role, _), (b, places) in self.many.items():
            me = bpy.data.meshes.new("one"); b.to_mesh(me); b.free()
            for M in places:
                n = len(self.bm(role).verts); self.bm(role).from_mesh(me); self.bm(role).verts.ensure_lookup_table(); bmesh.ops.transform(self.bm(role), matrix=M, verts=self.bm(role).verts[n:])
            bpy.data.meshes.remove(me)
        self.many = {}; out = {}
        for role, b in self.one.items():
            if b.faces:
                bmesh.ops.recalc_face_normals(b, faces=b.faces) if role != "wall" else None; me = bpy.data.meshes.new(role); b.to_mesh(me); out[role] = me
            b.free()
        return out

    def bm(self, role):
        return self.one.setdefault(role, bmesh.new())

    def box(self, role, lo, hi, M=Matrix.Identity(4)):
        cube(self.bm(role), lo, hi, M)

    def show(self, role, key, make, M):
        if (role, key) not in self.many:
            b = bmesh.new(); make(b); self.many[(role, key)] = (b, [])
        self.many[(role, key)][1].append(M)


def cube(bm, lo, hi, M=Matrix.Identity(4)):
    v = [bm.verts.new(M @ Vector((x, y, z))) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
        bm.faces.new([v[i] for i in f])


def outline(plan, w, d):
    if plan == "L":
        return [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, 0), (0, 0), (0, d / 2), (-w / 2, d / 2)]
    if plan == "U":
        return [(-w / 2, -d / 2), (-w / 6, -d / 2), (-w / 6, d / 6), (w / 6, d / 6), (w / 6, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    if plan:
        p = [tuple(float(c) for c in q.split(",")) for q in plan.split("/")]; area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1])); return p if area > 0 else p[::-1]
    return [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]


def make(w, d, floors=3, storey=3.1, bay=2.4, style="city", roof="flat", pitch=32, shop=0, balcony=0, lit=0, plan="", seed=0, door=1, chimney=None):
    """Lengths in metres. Returns Parts."""
    if style not in STYLES:
        raise ValueError(f"styles are {', '.join(STYLES)}")
    if roof not in ROOFS:
        raise ValueError(f"roofs are {', '.join(ROOFS)}")
    s, rnd, P = STYLES[style], random.Random(seed), Parts(); pts = outline(plan, w, d); floors = max(1, int(floors)); ground = storey * (1.25 if shop else 1.08 if style in ("city", "industrial") else 1.0); levels = [0.0] + [ground + storey * i for i in range(floors)]; top = levels[-1]; first = True
    if len(pts) != 4 and roof in ("gable", "hip", "shed"):
        roof = "flat"  # only a rectangle carries a simple ridge
    for a, b in zip(pts, pts[1:] + pts[:1]):
        A, B = Vector((*a, 0)), Vector((*b, 0)); L = (B - A).length; along = (B - A) / L; out = Vector((along.y, -along.x, 0)); M = Matrix.Translation(A) @ Matrix((along, -out, Vector((0, 0, 1)))).transposed().to_4x4()  # x along the wall, y inwards, z up
        n = max(1, round(L / bay)); step = L / n; side = max(.12, step * .02); front = out.y < -.7; mid = n // 2
        for f in range(floors):
            z0, z1 = levels[f], levels[f + 1]; h = z1 - z0; holes = []
            for i in range(n):
                x0 = i * step; low = f == 0
                if low and shop and front:
                    door_here = i == mid and door; ww, wh, sl = step * .84, h * (.80 if not door_here else .84), h * (.12 if not door_here else 0); kind = "shopdoor" if door_here else "shop"
                elif low and front and door and i == mid and first:
                    ww, wh, sl, kind = min(1.25, step * .6), min(2.35, h * .82), 0.0, "door"
                else:
                    ww, wh, sl, kind = step * s["ww"], h * s["wh"], h * s["sill"], "window"
                cx = x0 + step / 2; holes.append((cx - ww / 2, cx + ww / 2, z0 + sl, z0 + sl + wh, kind))
            wall_face(P.bm("wall"), 0, L, z0, z1, holes, s["reveal"], M)
            for x0, x1, y0, y1, kind in holes:
                W, H = x1 - x0, y1 - y0; at = M @ Matrix.Translation((x0, s["reveal"], y0)); key = (kind, round(W, 3), round(H, 3))
                if kind in ("window", "shop", "shopdoor"):
                    bars = s["bars"] if kind == "window" else (2, 1) if kind == "shop" else (2, 1); P.show("frame", key, lambda q, W=W, H=H, bars=bars, big=kind != "window": window(q, W, H, bars, .06 if not big else .08), at); on = rnd.random() < lit; P.show("lamp" if on else "glass", key, lambda q, W=W, H=H: cube(q, (.02, .035, .02), (W - .02, .047, H - .02)), at)
                else:
                    P.show("door", key, lambda q, W=W, H=H: leaf(q, W, H), at)
                if kind == "window" and s["sill"] > .12:
                    P.show("trim", ("sill", round(W, 3)), lambda q, W=W: cube(q, (-.07, -s["reveal"] - .07, -.07), (W + .07, .02, 0)), at)
                    if style in ("city", "brick", "house"):
                        P.show("trim", ("lintel", round(W, 3), style), lambda q, W=W: cube(q, (-.10, -s["reveal"] - (.05 if style == "city" else .012), 0), (W + .10, -s["reveal"] + .02, .16 if style == "city" else .13)), at @ Matrix.Translation((0, 0, H)))
                if kind == "window" and f > 0 and front and balcony and rnd.random() < balcony:
                    deep = 1.1; P.show("trim", ("slab", round(W, 2)), lambda q, W=W: cube(q, (-.35, -s["reveal"] - deep, -.16), (W + .35, -s["reveal"] + .02, 0)), M @ Matrix.Translation((x0, s["reveal"], z0 + .02 + (y0 - z0) * .15)))
                    P.show("metal", ("rail", round(W, 2)), lambda q, W=W: rail(q, W + .7, deep), M @ Matrix.Translation((x0 - .35, -deep, z0 + .02 + (y0 - z0) * .15)))
            if s["band"] and 0 < f:
                P.box("trim", (-.05, -.05, z0 - s["band"] / 2), (L + .05, .05, z0 + s["band"] / 2), M)
            if shop and f == 0 and front:
                P.box("trim", (-.06, -.14, z1 - .42), (L + .06, .05, z1 - .05), M)
        if s["base"]:
            gaps = sorted((x0, x1) for x0, x1, y0, _, k in holes_of(0, levels, n, step, s, shop, front, door, first, mid) if y0 < s["base"]); x = -.05
            for g0, g1 in gaps + [(L + .05, L + .05)]:
                if g0 > x:
                    P.box("trim", (x, -.05, 0), (g0, .04, s["base"]), M)
                x = g1
        if s["cornice"]:
            c = s["cornice"]; P.box("trim", (-c * .7, -c * .7, top - c * .4), (L + c * .7, .1, top), M); P.box("trim", (-c * .4, -c * .4, top - c), (L + c * .4, .1, top - c * .4), M)
            if style == "city":
                k = max(2, round(L / .55))
                for i in range(k):
                    P.show("trim", "bracket", lambda q: cube(q, (-.07, -c * .62, -c * 1.35), (.07, .02, -c * .4)), M @ Matrix.Translation((L * (i + .5) / k, 0, top)))
        if front and first:
            first = False
    roofing(P, pts, top, roof, pitch, s, style, rnd, floors, chimney);
    return P


def holes_of(f, levels, n, step, s, shop, front, door, first, mid):
    h = levels[f + 1] - levels[f]; out = []
    for i in range(n):
        cx = i * step + step / 2
        if shop and front:
            here = i == mid and door; ww, sl = step * .84, h * (.12 if not here else 0)
        elif front and door and i == mid and first:
            ww, sl = min(1.25, step * .6), 0.0
        else:
            ww, sl = step * s["ww"], h * s["sill"]
        out.append((cx - ww / 2, cx + ww / 2, sl, 0, ""))
    return out


def wall_face(bm, x0, x1, z0, z1, holes, deep, M):
    """A wall with openings: flat quads around them and the sides of each opening. No booleans, so it is always clean."""
    xs = sorted({x0, x1, *(h[0] for h in holes), *(h[1] for h in holes)}); zs = sorted({z0, z1, *(h[2] for h in holes), *(h[3] for h in holes)}); made = {}

    def v(x, y, z):
        k = (round(x, 5), round(y, 5), round(z, 5)); made[k] = made.get(k) or bm.verts.new(M @ Vector((x, y, z))); return made[k]

    def quad(*p):
        q = [v(*c) for c in p]
        if len(set(q)) == 4:
            bm.faces.new(q)
    for a, b in zip(xs, xs[1:]):
        for c, d in zip(zs, zs[1:]):
            if not any(h[0] <= a + 1e-6 and b <= h[1] + 1e-6 and h[2] <= c + 1e-6 and d <= h[3] + 1e-6 for h in holes):
                quad((a, 0, c), (b, 0, c), (b, 0, d), (a, 0, d))
    for a, b, c, d, _ in holes:
        X, Z = [x for x in xs if a - 1e-6 <= x <= b + 1e-6], [z for z in zs if c - 1e-6 <= z <= d + 1e-6]
        for p, q in zip(X, X[1:]):
            quad((p, 0, c), (p, deep, c), (q, deep, c), (q, 0, c)); quad((p, 0, d), (q, 0, d), (q, deep, d), (p, deep, d))
        for p, q in zip(Z, Z[1:]):
            quad((a, 0, p), (a, 0, q), (a, deep, q), (a, deep, p)); quad((b, 0, p), (b, deep, p), (b, deep, q), (b, 0, q))


def window(bm, W, H, bars, t):
    for lo, hi in (((0, 0, 0), (W, .09, t)), ((0, 0, H - t), (W, .09, H)), ((0, 0, t), (t, .09, H - t)), ((W - t, 0, t), (W, .09, H - t))):
        cube(bm, lo, hi)
    n, m = bars; b = t * .55
    for i in range(1, n):
        x = W * i / n; cube(bm, (x - b / 2, .012, t), (x + b / 2, .075, H - t))
    for i in range(1, m):
        z = H * (i / m if m > 2 else .68); cube(bm, (t, .018, z - b / 2), (W - t, .068, z + b / 2))


def leaf(bm, W, H):
    t = .07; cube(bm, (0, 0, 0), (t, .12, H)); cube(bm, (W - t, 0, 0), (W, .12, H)); cube(bm, (t, 0, H - t), (W - t, .12, H)); cube(bm, (t, .05, 0), (W - t, .09, H - t))
    for z0, z1 in ((.12, H * .40), (H * .46, H * .92 - t)):
        for x0, x1 in ((t + .10, W / 2 - .05), (W / 2 + .05, W - t - .10)):
            cube(bm, (x0, .030, z0), (x1, .055, z1))
    cube(bm, (W - t - .14, .0, H * .43), (W - t - .10, .05, H * .43 + .13))


def rail(bm, W, D, H=1.0):
    for lo, hi in (((0, 0, H - .04), (W, .04, H)), ((0, 0, H - .04), (.04, D, H)), ((W - .04, 0, H - .04), (W, D, H)), ((0, 0, .06), (W, .03, .09)), ((0, 0, .06), (.03, D, .09)), ((W - .03, 0, .06), (W, D, .09))):
        cube(bm, lo, hi)
    n = max(2, round(W / .13))
    for i in range(n + 1):
        x = .015 + (W - .03) * i / n; cube(bm, (x - .009, .006, .09), (x + .009, .024, H - .04))
    n = max(2, round(D / .13))
    for i in range(1, n + 1):
        for x in (.006, W - .024):
            y = D * i / n; cube(bm, (x, y - .018, .09), (x + .018, y, H - .04))


def shrink(pts, t):
    """The outline moved inwards."""
    out = []
    for i, p in enumerate(pts):
        a, b, c = Vector(pts[i - 1]), Vector(p), Vector(pts[(i + 1) % len(pts)]); u, v = (b - a).normalized(), (c - b).normalized(); n1, n2 = Vector((-u.y, u.x)), Vector((-v.y, v.x)); m = n1 + n2; out.append(tuple(b + m * (t / max(m.dot(n1), .2))))
    return out


def prism(bm, pts, z0, z1, sides=True):
    a, b = [bm.verts.new((*p, z0)) for p in pts], [bm.verts.new((*p, z1)) for p in pts]; bm.faces.new(a[::-1]); bm.faces.new(b)
    for i in range(len(pts)):
        k = (i + 1) % len(pts); bm.faces.new((a[i], a[k], b[k], b[i]))


def roofing(P, pts, top, kind, pitch, s, style, rnd, floors, chimney):
    if kind == "none":
        return
    x0, x1, y0, y1 = min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts)
    if kind == "flat":
        high = .55 if style != "modern" else .25; prism(P.bm("roof_flat"), shrink(pts, .02), top - .25, top + .03); outer, inner = pts, shrink(pts, .25); bm = P.bm("wall"); n = len(pts); ring = [[bm.verts.new((*p, z)) for p in q] for q, z in ((outer, top), (outer, top + high), (inner, top + high), (inner, top + .03))]
        for a, b in zip(ring, ring[1:]):
            for i in range(n):
                k = (i + 1) % n; bm.faces.new((a[i], a[k], b[k], b[i]))
        cap, caps = shrink(pts, -.05), shrink(pts, .30); bm = P.bm("trim"); ring = [[bm.verts.new((*p, z)) for p in q] for q, z in ((cap, top + high), (cap, top + high + .07), (caps, top + high + .07), (caps, top + high))]
        for a, b in zip(ring, ring[1:] + ring[:1]):
            for i in range(n):
                k = (i + 1) % n; bm.faces.new((a[i], a[k], b[k], b[i]))
        for _ in range(max(1, int((x1 - x0) * (y1 - y0) / 60))):  # what stands on flat roofs
            w, d, h = rnd.uniform(.8, 1.8), rnd.uniform(.8, 1.4), rnd.uniform(.7, 1.3); x, y = rnd.uniform(x0 + 1.2, max(x0 + 1.3, x1 - 1.2 - w)), rnd.uniform(y0 + 1.2, max(y0 + 1.3, y1 - 1.2 - d))
            if inside((x, y), pts) and inside((x + w, y + d), pts):
                P.box("metal", (x, y, top + .03), (x + w, y + d, top + h)); P.box("metal", (x + w * .2, y + d * .2, top + h), (x + w * .8, y + d * .8, top + h + .12))
        return
    over = .45; tan = math.tan(math.radians(pitch)); along_x = (x1 - x0) >= (y1 - y0); t = .16; bm = P.bm("roof")
    a, b, c, d = (x0, x1, y0, y1) if along_x else (y0, y1, x0, x1); half = (d - c) / 2; T = (lambda x, y, z: Vector((x, y, z))) if along_x else (lambda x, y, z: Vector((y, x, z))); rise = half * tan

    def slab(*p):
        n = (p[1] - p[0]).cross(p[2] - p[0]).normalized(); n = n if n.z > 0 else -n; lo, hi = [bm.verts.new(q) for q in p], [bm.verts.new(q + n * t) for q in p]; bm.faces.new(lo); bm.faces.new(hi)
        for i in range(len(p)):
            k = (i + 1) % len(p); bm.faces.new((lo[i], lo[k], hi[k], hi[i]))
    e = over * tan
    if kind == "gable":
        slab(T(a - over, c - over, top - e), T(b + over, c - over, top - e), T(b + over, c + half, top + rise), T(a - over, c + half, top + rise)); slab(T(a - over, d + over, top - e), T(b + over, d + over, top - e), T(b + over, c + half, top + rise), T(a - over, c + half, top + rise)); w = P.bm("wall")
        for x, y in ((a, a + .25), (b, b - .25)):
            f = [[w.verts.new(T(q, c, top)), w.verts.new(T(q, d, top)), w.verts.new(T(q, c + half, top + rise))] for q in (x, y)]; w.faces.new(f[0]); w.faces.new(f[1]); [w.faces.new((f[0][i], f[0][(i + 1) % 3], f[1][(i + 1) % 3], f[1][i])) for i in range(3)]
    elif kind == "hip":
        r0, r1 = (a + half, b - half) if b - a > 2 * half else ((a + b) / 2,) * 2; A, B, C, D = T(a - over, c - over, top - e), T(b + over, c - over, top - e), T(b + over, d + over, top - e), T(a - over, d + over, top - e); R0, R1 = T(r0, c + half, top + rise), T(r1, c + half, top + rise)
        for q in ((A, B, R1, R0), (C, D, R0, R1), (B, C, R1), (D, A, R0)):
            slab(*[p for i, p in enumerate(q) if i == 0 or (p - q[i - 1]).length > 1e-5])
    else:
        full = (d - c) * tan; slab(T(a - over, c - over, top - e), T(b + over, c - over, top - e), T(b + over, d + over, top + full + e), T(a - over, d + over, top + full + e)); w = P.bm("wall")
        for x, y in ((a, a + .25), (b, b - .25)):
            f = [[w.verts.new(T(q, c, top)), w.verts.new(T(q, d, top)), w.verts.new(T(q, d, top + full))] for q in (x, y)]; w.faces.new(f[0]); w.faces.new(f[1]); [w.faces.new((f[0][i], f[0][(i + 1) % 3], f[1][(i + 1) % 3], f[1][i])) for i in range(3)]
        cube(w, tuple(T(a, d - .25, top)) if along_x else tuple(T(a, d - .25, top)), tuple(T(b, d, top + full)))
    if chimney is None or chimney:
        for i in range(int(chimney or max(1, (b - a) // 9))):
            x = a + (b - a) * (i + .72) / max(1, int(chimney or max(1, (b - a) // 9))) - .4; q = T(x, c + half + half * .35, 0); z = top + rise * .5; P.box("wall", (q.x - .32, q.y - .32, z), (q.x + .32, q.y + .32, top + rise + .75)); P.box("trim", (q.x - .38, q.y - .38, top + rise + .75), (q.x + .38, q.y + .38, top + rise + .87))


def inside(p, pts):
    x, y, c = *p, False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c
