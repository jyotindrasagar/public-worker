"""Colour: measures shots, evens them out, and makes looks. Everything is measured on this PC.

  measure <file> [--at S]          the numbers a colourist reads: black, middle, white, cast, colourfulness, skin, clipping
  plan <job.json>                  {"shots": [{"id", "media", "from", "to", "start", "end", "track"}], "out": folder, "reference": picture?,
                                    "target": {..}?, "look": recipe?, "strength": 0-1, "ignore": [x0, y0, x1, y1]?}
                                   -> one correction per shot (slope, offset, power, saturation) that keeps neighbours alike, and a
                                      before/after sheet. Neighbours are shots that follow each other or are stacked at the same time.
  look <recipe.json> <out.cube>    a look as a 33-point LUT; recipe keys: contrast, saturation, black, white, tint, shadows, highlights,
                                   split, fade, hues {name: {hue, sat, light}}, or reference + from (pictures) to learn one

A correction is an ASC CDL: out = clip(in * slope + offset) ^ power, then saturation around Rec.709 luma. Premiere (effect
"ASC CDL") and DaVinci (node) do exactly this sum, so what the sheet shows is what the timeline gets.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
import numpy as np
from scipy.optimize import least_squares

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LUMA = np.array([.2126, .7152, .0722])
STILL = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp")
Q = np.array([.02, .1, .25, .5, .75, .9, .98])
NEUTRAL = {"slope": [1, 1, 1], "offset": [0, 0, 0], "power": [1, 1, 1], "saturation": 1}


# ---------- colour maths ----------
M = np.array([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750], [.0193339, .1191920, .9503041]])
WHITE = np.array([.95047, 1, 1.08883])


def lab(x):
    x = np.clip(x, 0, 1); lin = np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)
    t = lin @ M.T / WHITE; f = np.where(t > .008856, np.cbrt(np.maximum(t, 1e-9)), 7.787 * t + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def unlab(v):
    fy = (v[..., 0] + 16) / 116; f = np.stack([fy + v[..., 1] / 500, fy, fy - v[..., 2] / 200], -1)
    t = np.where(f > .206893, f ** 3, (f - 16 / 116) / 7.787) * WHITE; lin = np.clip(t @ np.linalg.inv(M).T, 0, 1)
    return np.where(lin <= .0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - .055)


def cdl(x, c):
    y = np.clip(x * np.array(c["slope"]) + np.array(c["offset"]), 0, 1) ** np.array(c["power"])
    g = (y @ LUMA)[..., None]
    return np.clip(g + c["saturation"] * (y - g), 0, 1)


# ---------- reading ----------
def info(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,color_transfer,color_space,pix_fmt:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", creationflags=NOWIN)
    d = json.loads(r.stdout or "{}"); s = (d.get("streams") or [{}])[0]
    return {"w": s.get("width"), "h": s.get("height"), "transfer": s.get("color_transfer"), "seconds": float(d.get("format", {}).get("duration") or 0)}


def frame(path, at=0.0, width=320):
    """One frame as (h, w, 3) in 0-1."""
    still = str(path).lower().endswith(STILL)
    r = subprocess.run(["ffmpeg", "-v", "error", *([] if still else ["-ss", f"{max(0, at):.3f}"]), "-i", str(path), "-frames:v", "1", "-vf", f"scale={width}:-2:flags=area,format=rgb24", "-f", "image2pipe", "-c:v", "ppm", "-"],
                       capture_output=True, creationflags=NOWIN)
    b = r.stdout
    if not b.startswith(b"P6"):
        raise ValueError(f"could not read a frame of {Path(path).name} at {at:.2f} s")
    _, wh, _, raw = b.split(b"\n", 3); w, h = map(int, wh.split())
    return np.frombuffer(raw, np.uint8)[:w * h * 3].reshape(h, w, 3) / 255.0


def see_through(path):
    """A logo or title: a picture with real transparency."""
    if not str(path).lower().endswith((".png", ".tif", ".tiff", ".webp", ".psd")):
        return False
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", "scale=64:64,format=rgba", "-f", "rawvideo", "-"], capture_output=True, creationflags=NOWIN)
    a = np.frombuffer(r.stdout, np.uint8)[3::4]
    return len(a) > 0 and (a < 250).mean() > .03


def pixels(f, ignore=None):
    """The part that is judged: no text area, no letterbox bars."""
    h, w, _ = f.shape; keep = np.ones((h, w), bool)
    if ignore:
        x0, y0, x1, y1 = ignore; keep[int(y0 * h):int(np.ceil(y1 * h)), int(x0 * w):int(np.ceil(x1 * w))] = False
    dark = f.max(2) < .025
    for rows in (range(h), range(h - 1, -1, -1)):
        for y in rows:
            if dark[y].mean() < .995:
                break
            keep[y] = False
    for cols in (range(w), range(w - 1, -1, -1)):
        for x in cols:
            if dark[:, x].mean() < .995:
                break
            keep[:, x] = False
    p = f[keep]
    return p if len(p) > 200 else f.reshape(-1, 3)


# ---------- measuring ----------
def neutral(v, near=(0.0, 0.0)):
    """The colour of the light: where the greyest surfaces sit, not where grass, clothes or neon do. -> (a, b), how much there was"""
    c, w = np.array(near, float), np.ones(len(v))
    for width in (26, 16, 12):  # start wide, settle on the densest pale colour
        w = np.exp(-.5 * (((v[:, 1:] - c) ** 2).sum(1) / width ** 2)) * np.exp(-.5 * (np.hypot(v[:, 1], v[:, 2]) / 22) ** 2) * np.clip(v[:, 0] / 12, 0, 1); c = (w[:, None] * v[:, 1:]).sum(0) / (w.sum() + 1e-9)
    return c, float(w.sum()) / max(1, len(v)) * 1000


def stats(p):
    """What is compared between shots: seven levels of lightness, the cast in shadows/middle/highlights, colourfulness."""
    v = lab(p); L = v[:, 0]; q = np.quantile(L, Q)
    bands = [(L <= q[2]), (L > q[2]) & (L < q[4]), (L >= q[4])]
    whole = neutral(v)
    cast = []
    for b in bands:  # a band with little grey in it leans on the whole picture
        n, w = (neutral(v[b], whole[0]) if b.sum() > 40 else (whole[0], 0)); k = min(1, w / 60); cast.append(n * k + whole[0] * (1 - k))
    return np.concatenate([q, np.ravel(cast), [np.hypot(v[:, 1], v[:, 2]).mean()]])


def skin(p):
    v = lab(p); h, c = np.degrees(np.arctan2(v[:, 2], v[:, 1])), np.hypot(v[:, 1], v[:, 2])
    m = (h > 25) & (h < 80) & (c > 12) & (c < 48) & (v[:, 0] > 25) & (v[:, 0] < 88)
    return m


def read_out(p, src=None):
    s = stats(p); m = skin(p); r = {"black": s[0], "low": s[1], "middle": s[3], "high": s[5], "white": s[6], "cast_a": s[9], "cast_b": s[10], "colourfulness": s[13]}
    r = {k: round(float(x), 1) for k, x in r.items()}
    r["clipped_white"], r["crushed_black"] = round(float((p.min(1) > .985).mean() * 100), 1), round(float((p.max(1) < .012).mean() * 100), 1)
    if m.mean() > .04:
        v = lab(p[m]).mean(0); r["skin"] = {"share": round(float(m.mean()), 2), "hue": round(float(np.degrees(np.arctan2(v[2], v[1])))), "lightness": round(float(v[0]))}
    say = []
    if s[0] > 13 and s[6] < 82 and s[13] < 14:
        say.append("looks like log footage: convert it with the camera's LUT or colour management before grading")
    if src and src.get("transfer") in ("arib-std-b67", "smpte2084"):
        say.append("HDR footage: the numbers are only right after conversion to Rec.709")
    if say:
        r["warning"] = "; ".join(say)
    return r


# ---------- solving ----------
W = np.concatenate([[1.1, .8, .5, .7, .5, .8, 1.1], np.full(6, 1.0), [.6]])  # weight of each statistic


def sample(p, n):
    """n pixels spread evenly from dark to bright, so the sample measures like the picture."""
    return p if len(p) <= n else p[np.argsort(p @ LUMA, kind="stable")[np.linspace(0, len(p) - 1, n).astype(int)]]


def solve(p, goal, free=1.0):
    """The gentlest correction that brings a shot's numbers to the goal."""
    x = sample(p, 4000); goal = goal + stats(x) - stats(p)
    m = skin(x); has = m.mean() > .06; lift = goal[0] > stats(x)[0] + 1  # only when a lifted black was asked for

    def unpack(z):
        return {"slope": np.exp(z[0] + z[1:4]), "offset": z[4] + z[5:8], "power": np.exp(z[8] + z[9:12]), "saturation": np.exp(z[12])}
    keep = np.concatenate([[3], [14] * 3, [28], [55] * 3, [4], [14] * 3, [4]]) / free

    def cost(z):
        y = cdl(x, unpack(z)); r = (stats(y) - goal) * W / 4
        r = np.sign(r) * np.minimum(np.abs(r), 3 + .25 * np.abs(r))  # one hopeless number must not wreck the rest
        extra = [max(0, (y.min(1) > .985).mean() - (x.min(1) > .985).mean() - .01) * 40, max(0, (y.max(1) < .012).mean() - (x.max(1) < .012).mean() - .02) * 25]
        if not lift:
            extra.append(float(cdl(np.zeros((1, 3)), unpack(z)).max()) * 90)  # pure black, letterbox bars too, stays black
        if has:  # faces stay skin coloured
            v = lab(y[m]).mean(0); h = np.degrees(np.arctan2(v[2], v[1])); extra.append(max(0, 38 - h, h - 68) * .12)
        return np.concatenate([r, extra, z * keep * .22])
    hi = np.array([.6] + [.35] * 3 + [.12] + [.05] * 3 + [.7] + [.3] * 3 + [.35])
    z = least_squares(lambda u: cost(u - 2), np.full(13, 2.0), bounds=(2 - hi, 2 + hi), diff_step=2e-3, max_nfev=40).x - 2;  # around 2: at 0 its measuring step would vanish
    c = unpack(z)
    return {"slope": [round(float(v), 4) for v in c["slope"]], "offset": [round(float(v), 4) for v in c["offset"]], "power": [round(float(v), 4) for v in c["power"]], "saturation": round(float(c["saturation"]), 3)}


def goal_of(t: dict, base):
    """A target in words the notes use -> the statistics it means; what is not named stays as in base."""
    g = base.copy(); names = {"black": 0, "middle": 3, "white": 6}
    pts = [(names[k], float(t[k])) for k in names if t.get(k) is not None]
    if pts:
        idx = [i for i, _ in pts]; d = np.interp(np.arange(7), idx, [v - base[i] for i, v in pts]); g[:7] = base[:7] + d
    for k, off in (("a", 0), ("b", 1)):
        if t.get(k) is not None:
            shift = float(t[k]) - base[9 + off]; g[[7 + off, 9 + off, 11 + off]] += np.array([.6, 1, .8]) * shift
    if t.get("colourfulness") is not None:
        g[13] = float(t["colourfulness"])
    return g


def gap(a, b):
    """How different two shots look side by side, roughly in units an eye can see (under 4: alike, over 10: a jump)."""
    d = np.abs(a - b)
    return float(.35 * d[[0, 3, 6]].mean() + .8 * np.hypot(a[9] - b[9], a[10] - b[10]) + .25 * np.hypot(a[7] - b[7], a[8] - b[8]) + .25 * np.hypot(a[11] - b[11], a[12] - b[12]) + .2 * d[13])


def neighbours(shots):
    out = []
    for i, a in enumerate(shots):
        for j, b in enumerate(shots):
            if i < j:
                over = min(a["end"], b["end"]) - max(a["start"], b["start"]); near = min(abs(a["end"] - b["start"]), abs(b["end"] - a["start"]))
                if over > .1:
                    out.append((i, j, 1.0))
                elif near < .12:
                    out.append((i, j, 1.0))
    return out


def goals(S, links, common, strength, asked=False):
    """Each shot's goal: near its neighbours and the timeline's light, without relighting it.
    Real black is never lifted and real white never dulled; how colourful a scene is stays mostly its own."""
    n, k = S.shape; own = np.concatenate([[.5, .8, 1.2, 1.6, 1.2, .8, .5], np.full(6, .22), [1.1]]) * (1.6 - strength)
    G = np.empty_like(S)
    for c in range(k):
        A = np.diag(np.full(n, own[c] + .5)); y = own[c] * S[:, c] + .5 * common[c]
        for i, j, w in links:
            w = w * (.3 if c < 7 else .8 if c < 13 else .2); A[i, i] += w; A[j, j] += w; A[i, j] -= w; A[j, i] -= w
        G[:, c] = np.linalg.solve(A, y)
    room = np.concatenate([[14, 13, 11, 9, 11, 13, 16], np.full(6, 30), [9]]) * (.5 + strength)
    G = S + np.clip(G - S, -room, room) * np.clip(.45 + .75 * strength, 0, 1)
    if not asked:
        G[:, 0] = np.minimum(G[:, 0], np.maximum(S[:, 0], 1)); G[:, 1] = np.minimum(G[:, 1], S[:, 1] + 1.5)
        G[:, 6] = np.maximum(G[:, 6], S[:, 6] - 3); G[:, 5] = np.maximum(G[:, 5], S[:, 5] - 5)
    return G


# ---------- looks ----------
def hexrgb(h):
    h = h.lstrip("#"); return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)]) / 255


HUES = {"red": 30, "orange": 58, "yellow": 95, "green": 145, "cyan": 200, "blue": 275, "magenta": 335}


def apply_look(x, r):
    """The look in a fixed order: contrast, tints, split tone, hues, saturation, fade."""
    y = np.clip(x, 0, 1)
    if r.get("learned"):
        k = r["learned"]; v = lab(y); L = v[..., 0]
        v2 = np.stack([np.interp(L, k["L"], k["to"]), v[..., 1] * k["chroma"] + np.interp(L, k["L"], k["a"]), v[..., 2] * k["chroma"] + np.interp(L, k["L"], k["b"])], -1); y = unlab(v2)
    c = float(r.get("contrast") or 0) / 100
    if c:  # an S around middle grey that never clips
        k = 1 + abs(c) * 1.6; piv = .42; s = np.where(y < piv, piv * (y / piv) ** k, 1 - (1 - piv) * ((1 - y) / (1 - piv)) ** k)
        y = s if c > 0 else 2 * y - s
        y = np.clip(y, 0, 1)
    t = float(r.get("tint") or 0) / 100
    if t:  # as Premiere's Tint: luma mapped between two colours, mixed in
        g = (y @ LUMA)[..., None]; y = y * (1 - t) + t * (hexrgb(r.get("black", "#000000")) * (1 - g) + hexrgb(r.get("white", "#ffffff")) * g)
    s = float(r.get("split") if r.get("split") is not None else 20) / 100
    if r.get("shadows") or r.get("highlights"):
        g = (y @ LUMA)[..., None]
        for name, w in (("shadows", (1 - g) ** 2 * np.minimum(1, g * 8)), ("highlights", g ** 1.5 * np.minimum(1, (1 - g) * 8))):
            if r.get(name):
                h = hexrgb(r[name]); y = y + s * w * (h - h @ LUMA)
        y = np.clip(y, 0, 1)
    if r.get("hues"):
        v = lab(y); C, H = np.hypot(v[..., 1], v[..., 2]), np.degrees(np.arctan2(v[..., 2], v[..., 1])) % 360; L, dH, kC = v[..., 0].copy(), 0, 1
        for n, e in r["hues"].items():
            d = np.abs((H - HUES[n] + 180) % 360 - 180); w = np.exp(-.5 * (d / 20) ** 2) * np.clip(C / 12, 0, 1)
            dH = dH + w * float(e.get("hue") or 0); kC = kC * (1 + w * (float(e.get("sat", 100)) / 100 - 1)); L = L + w * float(e.get("light") or 0)
        y = unlab(np.stack([np.clip(L, 0, 100), C * kC * np.cos(np.radians(H + dH)), C * kC * np.sin(np.radians(H + dH))], -1))
    k = float(r.get("saturation") if r.get("saturation") is not None else 100) / 100
    if k != 1:
        g = (y @ LUMA)[..., None]; y = np.clip(g + k * (y - g), 0, 1)
    f = float(r.get("fade") or 0) / 100
    return np.clip(y * (1 - f * .18) + f * .09, 0, 1) if f else y


def learn(ref, src):
    """A look from a reference picture: its tone curve and its colour at each brightness, taken gently."""
    a, b = lab(src), lab(ref); q = np.linspace(.01, .99, 9); x, y = np.quantile(a[:, 0], q), np.quantile(b[:, 0], q)
    grid = np.linspace(0, 100, 17); y = np.clip(x + np.clip(y - x, -18, 18) * .8, 0, 100)
    x, u = np.unique(np.round(x, 3), return_index=True); y = y[u]
    to = np.interp(grid, np.concatenate([[0], x, [100]]), np.concatenate([[min(y[0], 4)], y, [100]])); to = np.maximum.accumulate(to)
    slope = np.clip(np.diff(to) / np.diff(grid), .35, 2.2); to = np.concatenate([[to[0]], to[0] + np.cumsum(slope * np.diff(grid))]); to = to * min(1, 100 / to[-1])

    def cast(v):
        out = []
        for g in grid:
            w = np.exp(-.5 * ((v[:, 0] - g) / 12) ** 2) * (np.hypot(v[:, 1], v[:, 2]) < 50) + 1e-9; out.append((w[:, None] * v[:, 1:]).sum(0) / w.sum() * min(1, w.sum() / 40))
        return np.array(out)
    d = np.clip(cast(b) - cast(a), -16, 16) * .8; ch = np.clip(np.hypot(b[:, 1], b[:, 2]).mean() / max(4, np.hypot(a[:, 1], a[:, 2]).mean()), .6, 1.5)
    d *= np.clip(np.minimum(grid, 100 - grid) / 8, 0, 1)[:, None]  # black stays black, white stays white
    return {"L": grid.round(2).tolist(), "to": to.round(2).tolist(), "a": d[:, 0].round(2).tolist(), "b": d[:, 1].round(2).tolist(), "chroma": round(float(1 + (ch - 1) * .7), 3)}


def cube(recipe, path, n=33):
    g = np.linspace(0, 1, n); b, gg, r = np.meshgrid(g, g, g, indexing="ij"); x = np.stack([r, gg, b], -1).reshape(-1, 3); y = apply_look(x, recipe)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(f'TITLE "{Path(path).stem}"\nLUT_3D_SIZE {n}\n' + "\n".join("%.6f %.6f %.6f" % tuple(v) for v in y) + "\n", encoding="ascii", errors="replace")
    return y


def as_cdl(recipe):
    """The nearest single CDL to a look, for apps that cannot load a LUT by script, and how far off it is (Lab units)."""
    g = np.linspace(0, 1, 9); x = np.stack(np.meshgrid(g, g, g, indexing="ij"), -1).reshape(-1, 3); v = lab(x); w = np.where(np.hypot(v[:, 1], v[:, 2]) < 45, 1, .25)[:, None]; want = apply_look(x, recipe)
    un = lambda z: {"slope": np.exp(z[:3]), "offset": z[3:6], "power": np.exp(z[6:9]), "saturation": float(np.exp(z[9]))}
    z = least_squares(lambda z: ((cdl(x, un(z)) - want) * w).ravel(), np.zeros(10), bounds=(-1.2, 1.2)).x; c = un(z)
    e = np.linalg.norm(lab(cdl(x, c)) - lab(want), axis=1)[w[:, 0] == 1].mean()
    return {**{k: [round(float(v), 4) for v in c[k]] for k in ("slope", "offset", "power")}, "saturation": round(c["saturation"], 3)}, round(float(e), 1)


def recipe_of(r):
    if r.get("reference"):
        src = np.concatenate([pixels(frame(p, 0)) for p in r["from"]]) if r.get("from") else r["_pixels"]
        r = {**r, "learned": learn(pixels(frame(r["reference"])), src)}
    return {k: v for k, v in r.items() if k not in ("reference", "from", "_pixels")}


# ---------- the sheet ----------
def sheet(rows, path, width=300, cols=4):
    """rows: (label, before, after). Pairs side by side, in timeline order."""
    h = max(int(round(width * b.shape[0] / b.shape[1])) for _, b, _ in rows); h = min(h, int(width * 1.35)); cols = min(cols, len(rows)) or 1; pad, head = 8, 24
    cw, ch = width * 2 + 2 + pad, h + head + pad; R = int(np.ceil(len(rows) / cols)); im = np.full((R * ch + pad, cols * cw + pad, 3), .11); text = []

    def fit(f):
        k = min(width / f.shape[1], h / f.shape[0]); W2, H2 = int(f.shape[1] * k), int(f.shape[0] * k)
        yy, xx = (np.arange(H2) / k).astype(int).clip(0, f.shape[0] - 1), (np.arange(W2) / k).astype(int).clip(0, f.shape[1] - 1); o = np.zeros((h, width, 3)); o[(h - H2) // 2:(h - H2) // 2 + H2, (width - W2) // 2:(width - W2) // 2 + W2] = f[yy][:, xx]; return o
    for i, (label, b, a) in enumerate(rows):
        y, x = divmod(i, cols); y, x = y * ch + pad, x * cw + pad; im[y + head:y + head + h, x:x + width] = fit(b); im[y + head:y + head + h, x + width + 2:x + 2 * width + 2] = fit(a)
        t = "".join(c if c.isalnum() or c in " .-_()" else " " for c in label)[:58]; text.append(f"drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text='{t}':x={x + 2}:y={y + 4}:fontsize=15:fontcolor=white")
    raw = (np.clip(im, 0, 1) * 255 + .5).astype(np.uint8); Path(path).parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{raw.shape[1]}x{raw.shape[0]}", "-i", "-", "-vf", ",".join(text), "-frames:v", "1", "-q:v", "3", str(path)], input=raw.tobytes(), capture_output=True, creationflags=NOWIN)
    if r.returncode:
        raise ValueError("could not write the sheet: " + r.stderr.decode(errors="ignore")[-200:])
    return str(path)


# ---------- plan ----------
def plan(job: dict) -> dict:
    shots, strength, out = job["shots"], float(job.get("strength", .7)), Path(job["out"]); out.mkdir(parents=True, exist_ok=True)

    def load(s):
        try:
            if see_through(s["media"]):
                return "a graphic with transparency, left alone", None
            still = s["media"].lower().endswith(STILL); a, b = float(s.get("from") or 0), float(s.get("to") or 0)
            at = [0] if still or b <= a else [a + (b - a) * k for k in ((.5,) if b - a < .5 else (.2, .5, .8))]
            f = [frame(s["media"], t) for t in at]; return f, info(s["media"])
        except Exception as e:
            return str(e), None
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(load, shots))
    failed = [{"id": s["id"], "error": g[0]} for s, g in zip(shots, got) if g[1] is None]
    live = [(s, g[0], g[1]) for s, g in zip(shots, got) if g[1] is not None]
    if not live:
        raise SystemExit("No shot could be read: " + (failed[0]["error"] if failed else "none given"))
    P = [sample(np.concatenate([pixels(f, job.get("ignore")) for f in fs]), 16000) for _, fs, _ in live]; S = np.array([stats(p) for p in P]); links = neighbours([s for s, _, _ in live])
    long = np.array([max(.3, s["end"] - s["start"]) for s, _, _ in live]); order = np.argsort(S, 0); common = np.empty(S.shape[1])
    for c in range(S.shape[1]):  # the middle of the timeline, counted in seconds on screen
        w = np.cumsum(long[order[:, c]]); at = .3 if c < 2 else .7 if c in (5, 6) else .5  # lean to the shots with a healthy range
        common[c] = S[order[np.searchsorted(w, w[-1] * at), c], c]
    if job.get("reference"):
        common = stats(pixels(frame(job["reference"])))
    if job.get("target"):
        common = goal_of(job["target"], common)
    G = goals(S, links, common, strength, bool(job.get("target") or job.get("reference")))
    free = .7 + .6 * strength
    if len(live) > 5:
        with ProcessPoolExecutor(min(8, max(2, (os.cpu_count() or 4) // 2))) as ex:
            fix = list(ex.map(solve, P, G, [free] * len(live)))
    else:
        fix = [solve(p, g, free) for p, g in zip(P, G)]
    A = np.array([stats(cdl(p, c)) for p, c in zip(P, fix)])
    recipe = None
    if job.get("look"):
        recipe = recipe_of({**job["look"], "_pixels": np.concatenate([cdl(p[::7], c) for p, c in zip(P, fix)])}); cube(recipe, out / "look.cube")
    rows, res = [], []
    for i, (s, fs, inf) in enumerate(live):
        mid = fs[len(fs) // 2]; aft = cdl(mid, fix[i]); aft = apply_look(aft, recipe) if recipe else aft
        r = read_out(P[i], inf); res.append({"id": s["id"], "name": s.get("name") or Path(s["media"]).stem, "track": s.get("track"), "start": round(s["start"], 2), "fix": fix[i], "before": r, "after": read_out(cdl(P[i], fix[i]))})
        rows.append((f"{i + 1}  {s['start']:.1f}s  {s.get('track') or ''}  {res[-1]['name']}", mid, aft))
    J0, J1 = [gap(S[i], S[j]) for i, j, _ in links], [gap(A[i], A[j]) for i, j, _ in links]
    worst = sorted(zip(J1, J0, links), key=lambda t: -t[0])[:5]
    pages = [sheet(rows[k:k + 24], out / f"sheet{'' if k == 0 else '-' + str(k // 24 + 1)}.jpg") for k in range(0, min(len(rows), 96), 24)]
    d = {"shots": res, "neighbour_jump": {"before": round(float(np.mean(J0)), 1), "after": round(float(np.mean(J1)), 1), "worst_before": round(max(J0), 1), "worst_after": round(max(J1), 1)} if links else None,
         "still_apart": [{"shots": [i + 1, j + 1], "jump": round(a, 1), "was": round(b, 1)} for a, b, (i, j, _) in worst if a > 8], "sheets": pages}
    if recipe:
        d["look"] = str(out / "look.cube"); d["look_cdl"], d["look_cdl_off_by"] = as_cdl(recipe)
    if failed:
        d["failed"] = failed
    (out / "plan.json").write_text(json.dumps(d, indent=1), encoding="utf-8")
    return d


def main():
    ap = argparse.ArgumentParser(prog="grade"); sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("measure"); m.add_argument("file"); m.add_argument("--at", type=float); p = sp.add_parser("plan"); p.add_argument("job"); k = sp.add_parser("look"); k.add_argument("recipe"); k.add_argument("out")
    a = ap.parse_args()
    if a.cmd == "measure":
        i = info(a.file); r = {**read_out(pixels(frame(a.file, a.at if a.at is not None else i["seconds"] / 2)), i)}
    elif a.cmd == "plan":
        r = plan(json.loads(Path(a.job).read_text(encoding="utf-8")))
    else:
        rec = recipe_of(json.loads(Path(a.recipe).read_text(encoding="utf-8"))); cube(rec, a.out); r = {"lut": str(Path(a.out).resolve()), "recipe": rec}
    sys.stdout.reconfigure(encoding="utf-8"); sys.stdout.write(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
