"""Clay: volumes that melt into each other, the way organic things are begun by hand: big masses, then planes and lines, grain last.

    root = clay detail=140 melt=1.2 | limb 3,2,1,.3 0,0,20 2,4,12 8,6,4 16,9,0 | limb 2,1.2,.3 0,0,18 -6,2,8 -14,-3,0 | ridge .5 1 0,0,20 2,4,12 | grain .25 1.5 kind=bark

Every word adds to, digs into or shapes what is there. Blender turns the volume into one closed skin; everything after that is an ordinary part."""

import math

import numpy as np

WORDS = ("ball", "egg", "limb", "block", "ring", "dig", "slice", "crease", "ridge", "grain", "gyroid", "relax")
GRAINS = ("rough", "rock", "bark", "scales", "wrinkle", "soft")


def smin(a, b, k):
    if k <= 0:
        return np.minimum(a, b)
    h = np.maximum(k - np.abs(a - b), 0) / k; return np.minimum(a, b) - h * h * k * .25


def curve(P, per=8):
    """Points along a soft line through these."""
    P = np.asarray(P, float)
    if len(P) < 3:
        return P
    Q = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]]); out = []
    for i in range(1, len(Q) - 2):
        a, b, c, d = Q[i - 1:i + 3]
        for t in np.arange(per) / per:
            out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return np.array(out + [P[-1]])


def turn(deg):
    a, b, c = np.radians(deg); X = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]); Y = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]]); Z = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]]); return Z @ Y @ X


# each: how far a point is from the skin (inside negative), and the box it lives in
def ball(c, r):
    c = np.asarray(c, float); return lambda x, y, z: np.sqrt((x - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2) - r, c - r, c + r


def egg(c, r, rot=(0, 0, 0)):
    c, r, R = np.asarray(c, float), np.asarray(r, float), turn(rot); big = float(r.max())

    def f(x, y, z):
        p = [R[0, i] * (x - c[0]) + R[1, i] * (y - c[1]) + R[2, i] * (z - c[2]) for i in range(3)]; a = np.sqrt(sum((q / k) ** 2 for q, k in zip(p, r))); b = np.sqrt(sum((q / (k * k)) ** 2 for q, k in zip(p, r))); return a * (a - 1) / np.maximum(b, 1e-9)
    return f, c - big, c + big


def block(c, s, soft=0.0, rot=(0, 0, 0)):
    c, h, R = np.asarray(c, float), np.asarray(s, float) / 2, turn(rot); soft = min(soft, float(h.min()) * .999); big = float(np.linalg.norm(h))

    def f(x, y, z):
        q = [np.abs(R[0, i] * (x - c[0]) + R[1, i] * (y - c[1]) + R[2, i] * (z - c[2])) - h[i] + soft for i in range(3)]; return np.sqrt(sum(np.maximum(k, 0) ** 2 for k in q)) + np.minimum(np.maximum(np.maximum(q[0], q[1]), q[2]), 0) - soft
    return f, c - big, c + big


def ring(c, R0, r, axis="z"):
    c = np.asarray(c, float); k = "xyz".index(axis)

    def f(x, y, z):
        q = [x - c[0], y - c[1], z - c[2]]; h = q.pop(k); return np.sqrt((np.sqrt(q[0] ** 2 + q[1] ** 2) - R0) ** 2 + h ** 2) - r
    return f, c - R0 - r, c + R0 + r


def limb(radii, pts, soft=True):
    """A body along a line, thick and thin as the radii say."""
    P = curve(pts) if soft else np.asarray(pts, float); s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]); r = np.interp(s / max(s[-1], 1e-9), np.linspace(0, 1, len(radii)), radii)

    def f(x, y, z):
        d = None
        for a, b, ra, rb in zip(P, P[1:], r, r[1:]):
            ab = b - a; L = float(ab @ ab)
            if L < 1e-18:
                continue
            t = np.clip(((x - a[0]) * ab[0] + (y - a[1]) * ab[1] + (z - a[2]) * ab[2]) / L, 0, 1); q = np.sqrt((x - a[0] - ab[0] * t) ** 2 + (y - a[1] - ab[1] * t) ** 2 + (z - a[2] - ab[2] * t) ** 2) - (ra + (rb - ra) * t); d = q if d is None else np.minimum(d, q)
        return d
    return f, (P - r[:, None]).min(0), (P + r[:, None]).max(0)


def flip(s):
    f, lo, hi = s; return lambda x, y, z: f(-x, y, z), np.array([-hi[0], lo[1], lo[2]]), np.array([-lo[0], hi[1], hi[2]])


class Clay:
    def __init__(self, lo, hi, detail):
        lo, hi = np.asarray(lo, float), np.asarray(hi, float); self.v = float((hi - lo).max()) / detail; self.lo = lo - 4 * self.v; n = np.ceil((hi - self.lo) / self.v).astype(int) + 5; self.far = 14 * self.v; self.D = np.full(tuple(n), self.far, np.float32); self.ax = [np.float32(self.lo[i] + np.arange(n[i]) * self.v) for i in range(3)]

    def put(self, shape, dig=False, melt=0.0):
        f, lo, hi = shape; m = self.far + melt; a = np.clip(np.floor((lo - m - self.lo) / self.v).astype(int), 0, self.D.shape); b = np.clip(np.ceil((hi + m - self.lo) / self.v).astype(int) + 1, 0, self.D.shape); s = tuple(slice(int(i), int(j)) for i, j in zip(a, b))
        if any(i >= j for i, j in zip(a, b)):
            return
        d = np.broadcast_to(f(self.ax[0][s[0]][:, None, None], self.ax[1][s[1]][None, :, None], self.ax[2][s[2]][None, None, :]), self.D[s].shape); self.D[s] = np.clip(-smin(-self.D[s], d, melt) if dig else smin(self.D[s], d, melt), -self.far, self.far)

    def slice(self, p, n, melt=0.0):
        """Takes away everything on the side n points to: a flat plane, as with a knife."""
        n = np.asarray(n, float) / np.linalg.norm(n); d = (self.ax[0][:, None, None] - p[0]) * n[0] + (self.ax[1][None, :, None] - p[1]) * n[1] + (self.ax[2][None, None, :] - p[2]) * n[2]; self.D = np.clip(-smin(-self.D, -d, melt), -self.far, self.far).astype(np.float32)

    def gyroid(self, cell, thick):
        """Leaves only a flowing lattice of what is there."""
        k = 2 * math.pi / cell; x, y, z = self.ax[0][:, None, None] * k, self.ax[1][None, :, None] * k, self.ax[2][None, None, :] * k; g = (np.abs(np.sin(x) * np.cos(y) + np.sin(y) * np.cos(z) + np.sin(z) * np.cos(x)) / k * .72 - thick / 2).astype(np.float32); self.D = np.clip(-smin(-self.D, -g, thick * .3), -self.far, self.far)

    def at(self, P):
        f = np.clip((np.asarray(P, float) - self.lo) / self.v, 0, np.array(self.D.shape) - 1.001); i = f.astype(int); t = f - i; out = 0.0
        for a in (0, 1):
            for b in (0, 1):
                for c in (0, 1):
                    out = out + (t[:, 0] if a else 1 - t[:, 0]) * (t[:, 1] if b else 1 - t[:, 1]) * (t[:, 2] if c else 1 - t[:, 2]) * self.D[i[:, 0] + a, i[:, 1] + b, i[:, 2] + c]
        return out

    def skin(self, P):
        """The nearest places on the surface, and which way it faces there."""
        P, e = np.array(P, float), np.eye(3) * self.v; N = None
        for _ in range(24):
            N = np.stack([self.at(P + e[i]) - self.at(P - e[i]) for i in range(3)], 1); N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9); P -= self.at(P)[:, None] * N
        return P, N

    def line(self, height, width, pts, melt):
        """A ridge laid on the surface (height above 0) or a crease cut into it, thinning out at both ends."""
        P = curve(pts, 10) if len(pts) > 1 else np.asarray(pts, float); S, N = self.skin(P); t = np.linspace(0, 1, len(S)); fade = np.clip(np.minimum(t, 1 - t) * 5, .15, 1) if len(S) > 1 else np.ones(1); r = width / 2 * (.55 + .45 * fade); h = abs(height) * fade
        C = S - N * (r - h)[:, None] if height > 0 else S + N * (r - h)[:, None]; self.put(limb(list(r), C, soft=False), dig=height < 0, melt=melt)

    def mesh(self, name):
        import bpy
        import openvdb
        band = 4 * self.v; g = openvdb.FloatGrid(2 * band); g.copyFromArray(np.clip(self.D, -band, band).astype(np.float32), (0, 0, 0), 0.0); p, q = g.convertToQuads(0.0); p = np.asarray(p, float) * self.v + self.lo; q = np.asarray(q, np.int32)
        if not len(q):
            raise ValueError("nothing left of the clay")
        me = bpy.data.meshes.new(name); me.vertices.add(len(p)); me.vertices.foreach_set("co", p.astype(np.float32).ravel()); me.loops.add(q.size); me.loops.foreach_set("vertex_index", q.ravel()); me.polygons.add(len(q)); me.polygons.foreach_set("loop_start", np.arange(0, q.size, 4, dtype=np.int32)); me.update(calc_edges=True); me.validate(); return me


def relax(me, times=2, by=.5):
    """Evens the skin out without shrinking it."""
    n = len(me.vertices); e = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get("vertices", e); e = e.reshape(-1, 2); P = np.empty(n * 3, np.float32); me.vertices.foreach_get("co", P); P = P.reshape(-1, 3).astype(float); c = np.maximum(np.bincount(e.ravel(), minlength=n), 1)[:, None]

    def pull(P):
        s = np.zeros_like(P); np.add.at(s, e[:, 0], P[e[:, 1]]); np.add.at(s, e[:, 1], P[e[:, 0]]); return s / c - P
    for _ in range(times):
        P = P + pull(P) * by; P = P - pull(P) * by * 1.04
    me.vertices.foreach_set("co", P.astype(np.float32).ravel()); me.update()


def grain(me, strength, size, kind="rough", seed=0):
    """The last layer, moved along the surface's own direction. rough: earth, dough; rock: flat chips and edges; bark: running lengthwise; scales: cells; wrinkle: skin folds; soft: slow waves."""
    from mathutils import Vector, noise
    if kind not in GRAINS:
        raise ValueError(f"grains are {', '.join(GRAINS)}")
    n = len(me.vertices); P = np.empty(n * 3, np.float32); me.vertices.foreach_get("co", P); P = P.reshape(-1, 3); N = np.empty(n * 3, np.float32); me.vertex_normals.foreach_get("vector", N); N = N.reshape(-1, 3); Q = P / size + seed * 13.7; out = np.empty(n)
    for i in range(n):
        v = Vector(Q[i])
        if kind == "rough":
            h = noise.fractal(v, .9, 2.0, 5) * .8
        elif kind == "soft":
            h = noise.noise(v)
        elif kind == "rock":
            d, _ = noise.voronoi(v * .8); w = noise.cell_vector(Vector((round(x) for x in v * .8))); h = (min(d[1] - d[0], .35) / .35 - .5) * .6 + noise.fractal(v * 2.2, 1.0, 2.0, 4) * .35 + (w.x - .5) * .25
        elif kind == "bark":
            q = Vector((v.x, v.y, v.z * .22)); q += Vector((noise.noise(v * .5), noise.noise(v * .5 + Vector((9, 0, 0))), 0)) * .5; h = noise.ridged_multi_fractal(q * 1.6, .8, 2.1, 4, 1.0, 2.0) * .55 - .8
        elif kind == "scales":
            d, _ = noise.voronoi(v * 1.1); h = min(d[1] - d[0], .3) / .3 - .6
        else:
            q = Vector((v.x * .35, v.y * .35, v.z * 1.5)); h = -(1 - abs(noise.noise(q + Vector((0, 0, noise.noise(v * .6))))) * 2) ** 3 * .9 + noise.fractal(v * 2, 1, 2, 3) * .15
        out[i] = h
    P += N * (out * strength)[:, None].astype(np.float32); me.vertices.foreach_set("co", P.ravel()); me.update()
