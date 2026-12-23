"""Rebuilding a picture: first the camera it was taken with, then side by side with what we have, and what differs most, in words and numbers."""

import math
import os

import bpy
import numpy as np
from mathutils import Matrix, Vector

import finish
import kit
import shots


# ---------- the camera of a photo ----------
def rotation(v):
    a = np.linalg.norm(v); k = v / a if a > 1e-12 else v; K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]]); return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def look_from(d):
    """World to camera for looking along -d (camera: x right, y down, z forward)."""
    z = -d / np.linalg.norm(d); x = np.cross(z, [0, 0, 1.0]); x = x / np.linalg.norm(x) if np.linalg.norm(x) > 1e-6 else np.array([1.0, 0, 0]); return np.stack([x, np.cross(z, x), z])


def solve(pairs, w, h, lens=None):
    """pairs: [[x, y, z] in the model (metres), [px, py] in the picture (from its top left corner)], four or more, not all on one line; six give the lens too.
    -> camera place, rotation, lens (for a 36 mm sensor) and how many pixels the points are off."""
    P = np.array([p[0] for p in pairs], float); Q = np.array([p[1] for p in pairs], float) - [w / 2, h / 2]; big = max(w, h)
    if len(P) < 4:
        raise kit.Bad("four points at least: corners of the model and where they are in the picture")
    c, size = P.mean(0), np.linalg.norm(np.ptp(P, 0)); X = (P - c) / size; best = None

    def err(v, R0):
        q = X @ (rotation(v[:3]) @ R0).T + v[3:6]; f = math.exp(v[6]); z = np.maximum(q[:, 2], 1e-3); return ((q[:, :2] / z[:, None]) * f - Q / big).ravel()
    for side in range(0, 360, 30):
        for up in (-10, 15, 45):
            d = np.array(shots.around(side, up)); R0 = look_from(d)
            for f0 in ([lens / 36] if lens else [1.0, 2.2]):
                q = X @ R0.T; spread = max(np.ptp(q[:, 0]), np.ptp(q[:, 1]), 1e-6); s2 = max(np.ptp(Q[:, 0]), np.ptp(Q[:, 1])) / big; z = f0 * spread / max(s2, 1e-6); v = np.array([0, 0, 0, Q[:, 0].mean() / big * z / f0, Q[:, 1].mean() / big * z / f0, z, math.log(f0)]); lam = 1e-2; e = err(v, R0); free = 6 if lens else 7
                for _ in range(60):
                    J = np.stack([(err(v + np.eye(7)[i] * 1e-6, R0) - e) / 1e-6 for i in range(free)], 1); A = J.T @ J
                    step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-9), -J.T @ e); n = v.copy(); n[:free] += step; n[6] = min(max(n[6], math.log(.25)), math.log(12)); e2 = err(n, R0)
                    if e2 @ e2 < e @ e:
                        done = abs(e @ e - e2 @ e2) < 1e-14; v, e, lam = n, e2, lam * .4
                        if done:
                            break
                    else:
                        lam *= 5
                        if lam > 1e8:
                            break
                if best is None or e @ e < best[0]:
                    best = (e @ e, v, R0)
            if best[0] < 1e-9:
                break
    e, v, R0 = best; R = rotation(v[:3]) @ R0; at = -R.T @ v[3:6] * size + c; M = Matrix([list(R[0]), list(-R[1]), list(-R[2])]).transposed()  # Blender's camera looks along -z with y up
    return {"at": [round(float(x), 5) for x in at], "turn": [round(math.degrees(x), 4) for x in M.to_euler()], "lens": round(36 * math.exp(v[6]), 2), "off_px": round(math.sqrt(e / len(P)) * big, 1)}


# ---------- side by side ----------
def fit(path, w, h):
    """A picture at that size, cropped in the middle when its shape differs."""
    im = bpy.data.images.load(path, check_existing=False); W, H = im.size; k = max(w / W, h / H); im.scale(max(w, round(W * k)), max(h, round(H * k))); a = np.empty(len(im.pixels), np.float32); im.pixels.foreach_get(a); a = a.reshape(im.size[1], im.size[0], -1)[..., :3]; a = shots.shown(a) if im.is_float else a; bpy.data.images.remove(im); y, x = (a.shape[0] - h) // 2, (a.shape[1] - w) // 2; return a[y:y + h, x:x + w, :3].copy()


def colours(a, n=5):
    """The main colours and how much of the picture each takes."""
    p = a[::max(1, a.shape[0] // 60), ::max(1, a.shape[1] // 80)].reshape(-1, 3); c = p[np.linspace(0, len(p) - 1, 1).astype(int)]
    while len(c) < n:  # start far apart
        c = np.vstack([c, p[np.min(((p[:, None] - c[None]) ** 2).sum(2), 1).argmax()]])
    for _ in range(14):
        k = ((p[:, None] - c[None]) ** 2).sum(2).argmin(1); c = np.array([p[k == i].mean(0) if (k == i).any() else c[i] for i in range(n)])
    s = np.bincount(k, minlength=n) / len(k); o = s.argsort()[::-1]; return [(c[i], float(s[i])) for i in o if s[i] > .01]


def hexa(c):
    return "#" + "".join(f"{int(round(min(1, max(0, float(x))) * 255)):02x}" for x in c)


def differences(ref, pic, most=5):
    """What the eye would notice first, strongest first."""
    lum = lambda a: a @ np.array([.2126, .7152, .0722]); R, P = lum(ref), lum(pic); say = []; h, w = R.shape; d = float(P.mean() - R.mean())
    if abs(d) > .03:
        say.append((abs(d) * 3, f"the whole picture is {'brighter' if d > 0 else 'darker'} than the reference ({P.mean():.2f} against {R.mean():.2f})"))
    sr, sp = float(np.percentile(R, 95) - np.percentile(R, 5)), float(np.percentile(P, 95) - np.percentile(P, 5))
    if abs(sr - sp) > .06:
        say.append((abs(sr - sp) * 2, f"{'more' if sp > sr else 'less'} contrast ({sp:.2f} against {sr:.2f})"))
    warm = lambda a: float((a[..., 0] - a[..., 2]).mean()); sat = lambda a: float((a.max(2) - a.min(2)).mean())
    if abs(warm(pic) - warm(ref)) > .03:
        say.append((abs(warm(pic) - warm(ref)) * 3, f"{'warmer' if warm(pic) > warm(ref) else 'cooler'} in colour"))
    if abs(sat(pic) - sat(ref)) > .04:
        say.append((abs(sat(pic) - sat(ref)) * 2, f"{'stronger' if sat(pic) > sat(ref) else 'paler'} colours"))
    names = [["bottom left", "bottom middle", "bottom right"], ["left", "middle", "right"], ["top left", "top middle", "top right"]]
    for i in range(3):
        for k in range(3):
            q = (slice(i * h // 3, (i + 1) * h // 3), slice(k * w // 3, (k + 1) * w // 3)); x = float(P[q].mean() - R[q].mean()) - d
            if abs(x) > .07:
                say.append((abs(x) * 1.6, f"{names[i][k]}: {'too bright' if x > 0 else 'too dark'} by {abs(x):.2f}, compared with the rest"))
    mine = colours(pic)
    for c, share in colours(ref):
        gap = min(float(np.linalg.norm(c - m)) for m, _ in mine)
        if gap > .16 and share > .03:
            say.append((gap * share * 6, f"the reference has {hexa(c)} on {share:.0%} of it; nothing close to that here"))
    return [t for _, t in sorted(say, key=lambda x: -x[0])[:most]]


def edges_of(mask, thick=1):
    m = mask; e = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1)); return shots.grow(e, thick)


def side_by_side(reference, picture, path, mask=None, width=900):
    """Above: the reference (with the outline of our model on it) and our picture. Below: both in plain greys, where light and dark are easiest to compare."""
    im = bpy.data.images.load(picture, check_existing=False); W, H = im.size; bpy.data.images.remove(im); w, h = width, round(width * H / W); ref, pic = fit(reference, w, h), fit(picture, w, h); say = differences(ref, pic); top = ref.copy()
    if mask is not None:
        m = mask[(np.arange(h) * mask.shape[0] // h)][:, (np.arange(w) * mask.shape[1] // w)]; top[edges_of(m)] = (1, .1, .1)

    def plain(a):
        g = a @ np.array([.2126, .7152, .0722]); k = max(2, w // 90); g = g[:h // k * k, :w // k * k].reshape(h // k, k, w // k, k).mean((1, 3)); g = np.repeat(np.repeat(g, k, 0), k, 1); out = np.zeros((h, w)); out[:g.shape[0], :g.shape[1]] = g; return np.repeat(np.round(out * 7)[..., None] / 7, 3, 2)
    big = np.ones((2 * h + 6, 2 * w + 6, 4), np.float32); big[h + 6:, :w, :3], big[h + 6:, w + 6:, :3] = top, pic; big[:h, :w, :3], big[:h, w + 6:, :3] = plain(ref), plain(pic); finish.write(big, path); return {"picture": path, "differs": say}


def match(name, reference, path, points=None, camera=None, light="three", size=900, clay=False, lens=None):
    """The model seen by the camera of the reference picture, next to it. points: see solve; camera: the answer of an earlier call."""
    im = bpy.data.images.load(reference, check_existing=False); W, H = im.size; bpy.data.images.remove(im)
    if not camera:
        if not points:
            raise kit.Bad("give points (corners of the model and where they are in the reference) or the camera of an earlier call")
        camera = solve(points, W, H, lens)
    w, h = (size, round(size * H / W)) if W >= H else (round(size * W / H), size); at = Vector(camera["at"]); lo, hi = shots.bounds(kit.visible(name)); d = at - (lo + hi) / 2; s, things = shots.stage(name, light, side=math.degrees(math.atan2(d.x, -d.y)), width=w, tall=h, floor="auto"); cam = s.camera  # the light stands to this camera as it does in any shot
    cam.constraints.clear(); cam.parent = None; cam.matrix_parent_inverse = Matrix.Identity(4); cam.location = at; cam.rotation_euler = [math.radians(x) for x in camera["turn"]]; cam.data.lens = camera["lens"]; cam.data.shift_x = cam.data.shift_y = 0
    lo, hi = shots.bounds(things); far = (at - (lo + hi) / 2).length; cam.data.clip_start, cam.data.clip_end = far * .01, far * 3000; import looks; looks.quality(s, w, h, 48, bounces=6, view="AgX")
    if clay:
        g = bpy.data.materials.new("clay"); [(o.data.materials.clear(), o.data.materials.append(g)) for o in things]
    bpy.context.view_layer.update(); f = os.path.splitext(path)[0] + "_ours.png"; looks.picture(s, f); m = shots.seen(s, things, 300)[::-1]; out = side_by_side(reference, f, path, m, w); return {**out, "ours": f, "camera": camera}
