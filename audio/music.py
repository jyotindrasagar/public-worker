"""How the engine hears rhythm, harmony and form. Used by engine.py; checked by tests/test_audio.py.

rhythm(y)    one exact tempo grid (or tracked beats when a live player drifts), bar length, first beats
strong(..)   the hits that are louder than the rest and keep coming back, by place in the bar
harmony(..)  a chord for every bar and the key, decided together
form(..)     sections from what changes bar to bar: level, bands, drums, sound colour
"""

from __future__ import annotations

import librosa
import numpy as np
from scipy.ndimage import maximum_filter1d, uniform_filter1d

SR, FPS = 44100, 100
NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
PROFILES = [(np.array(a, float), np.array(b, float)) for a, b in (
    ([5, 2, 3.5, 2, 4.5, 4, 2, 4.5, 2, 3.5, 1.5, 4], [5, 2, 3.5, 4.5, 2, 4, 2, 4.5, 3.5, 2, 1.5, 4]),  # Temperley
    ([1, .29, .5, .4, .6, .56, .32, .8, .31, .45, .42, .39], [1, .31, .44, .58, .33, .49, .29, .78, .43, .29, .53, .32]))]  # electronic music
SUB = ("", "e", "&", "a")


def _flux(y, n_fft, lo_hi):
    S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=SR // FPS))
    S, f = np.log1p(200 * S / (np.percentile(S.max(0), 99) + 1e-9)), librosa.fft_frequencies(sr=SR, n_fft=n_fft)
    out = []
    for lo, hi in lo_hi:
        d = np.maximum(0, np.diff(S[(f >= lo) & (f < hi)], axis=1, prepend=0)).mean(0)
        d = np.maximum(0, d - uniform_filter1d(d, FPS // 2))
        out.append(d / (np.percentile(d, 99.5) + 1e-9))
    return out


def _attack(y):
    """How hard the sound itself jumps, as the ear weighs it: a hi-hat is sharp but not strong."""
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=SR // FPS)); f = librosa.fft_frequencies(sr=SR, n_fft=2048)
    d = np.sqrt((np.maximum(0, np.diff(S[(f >= 30) & (f < 6000)], axis=1, prepend=0)) ** 2).sum(0))
    return d / (np.percentile(d, 99.5) + 1e-9)


def _at(env, t, w=0.035):
    """The strongest value within w seconds of each time."""
    m = maximum_filter1d(env, 2 * int(w * FPS) + 1)
    return m[np.clip(np.round(np.asarray(t) * FPS).astype(int), 0, len(m) - 1)]


def _tempo(env):
    """The beat whose 2nd, 4th and 8th repeats (or 3rd and 6th) also line up; then its length read off many beats at once."""
    e = env - env.mean()
    n = 1 << int(np.ceil(np.log2(2 * len(e))))
    raw = np.fft.irfft(np.abs(np.fft.rfft(e, n)) ** 2)[:min(len(e), 30 * FPS)]
    raw = raw / (raw[0] + 1e-9) * len(e) / np.maximum(len(e) - np.arange(len(raw)), len(e) / 3)
    ac = maximum_filter1d(raw, 3)
    bpm = np.arange(55, 200, .25)
    lag = lambda m: np.interp(m * 60 / bpm * FPS, np.arange(len(ac)), ac, right=0)
    s = .5 * lag(1) + .6 * lag(2) + 1.2 * np.maximum(lag(3) + .7 * lag(6), lag(4) + .7 * lag(8)) + .3 * lag(.5)
    s = np.maximum(s, 0) * np.exp(-.5 * (np.log2(bpm / 115) / .8) ** 2)
    p = 60 / float(bpm[int(np.argmax(s))]) * FPS
    for m in (4, 8, 16, 32):
        lo, hi = int(m * p - .25 * p), int(m * p + .25 * p) + 1
        if hi + 1 >= len(raw) or raw[lo:hi].max() < .06:
            break
        k = lo + int(np.argmax(raw[lo:hi]))
        a, b, c = raw[k - 1:k + 2]
        new = (k + (.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else 0)) / m
        if abs(new / p - 1) > .02:
            break
        p = new
    return 60 * FPS / p


def _follow(env, bpm, dur):
    """Tracks every beat, then straightens each stretch that really is steady. -> beats, share of the file that is steady, tempo of each stretch"""
    kw = dict(onset_envelope=env, sr=SR, hop_length=SR // FPS, bpm=bpm, trim=False)
    b = librosa.frames_to_time(librosa.beat.beat_track(tightness=300, **kw)[1], sr=SR, hop_length=SR // FPS)
    if len(b) < 8:
        return b, 0.0, []
    fine = maximum_filter1d(env, 3); w = np.interp(b, np.arange(len(env)) / FPS, fine) + .02
    out, i, good, runs = [], 0, 0, []

    def fit(i, j):
        k = np.arange(j - i); c = np.polyfit(k, b[i:j], 1, w=np.sqrt(w[i:j])); return c, np.abs(np.polyval(c, k) - b[i:j])
    while i < len(b):
        j = min(i + 8, len(b)); c, e = fit(i, j) if j - i > 2 else (None, None)
        while c is not None and j < len(b):
            c2, e2 = fit(i, j + 1)
            if np.average(e2, weights=w[i:j + 1]) > .018 or np.average(e2[-6:], weights=w[j - 5:j + 1]) > .03:
                break
            c, j = c2, j + 1
        if c is not None and j - i >= 24:
            out += list(np.polyval(c, np.arange(j - i))); good += j - i
            now = 60 / float(c[0])
            if runs and abs(runs[-1]["bpm"] / now - 1) < .004:
                runs[-1]["end"] = round(float(b[j - 1]), 2)
            else:
                runs.append({"start": round(float(b[i]), 2), "end": round(float(b[j - 1]), 2), "bpm": round(now, 2)})
        else:
            out += list(b[i:j])
        i = j
    out = np.array(out); step = 60 / bpm
    out = np.concatenate([out[:1], out[1:][np.diff(out) > .5 * step]])
    out = np.concatenate([np.arange(out[0] - step, 0, -step)[::-1], out, np.arange(out[-1] + step, dur - .02, step)])
    return out, good / len(b), runs


def rhythm(y):
    dur = len(y) / SR
    kick, = _flux(y, 2048, [(30, 130)])
    snare, crack, hat, full = _flux(y, 1024, [(150, 450), (1800, 6000), (8000, 17000), (30, 17000)])
    snare = np.sqrt(np.clip(snare, 0, 1.5) * np.clip(crack, 0, 1.5))
    env = kick + snare + full
    bpm = _tempo(env)
    beats, steady, runs = _follow(env, bpm, dur)
    if len(beats) >= 16:  # half or double? a backbeat sits on every second beat; one snare in four beats means the count is too fast
        s = _at(snare, beats); four = np.sort([s[i::4].mean() for i in range(4)])[::-1]
        if bpm >= 150 and four[0] > 2.2 * four[1]:
            bpm /= 2; beats, steady, runs = _follow(env, bpm, dur)
        elif bpm < 72 and four[0] < 1.4 * four[3]:
            bpm *= 2; beats, steady, runs = _follow(env, bpm, dur)
    if len(beats) > 1:
        bpm = 60 / float(np.median(np.diff(beats)))
    return {"dur": dur, "bpm": bpm, "steady": round(steady, 2), "tempo_map": runs, "beats": beats, "kick": kick, "snare": snare, "hat": hat, "full": full, "attack": _attack(y)}


def bars(r, chroma, cfps):
    """Bar length and first beat: what repeats every 3 or 4 beats, and where the bass and chords change."""
    b = r["beats"]
    if len(b) < 12:
        return 4, np.arange(0, len(b), 4)
    step = np.diff(b, append=2 * b[-1] - b[-2])
    slots = np.stack([_at(r[k], b + q * step) for k in ("kick", "snare", "hat") for q in (0, .25, .5, .75)])
    edge = np.clip((np.append(b, b[-1] + step[-1]) * cfps).astype(int), 0, chroma.shape[1] - 1)
    ch = np.stack([chroma[:, x:max(x + 1, z)].mean(1) for x, z in zip(edge[:-1], edge[1:])], 1)
    ch = ch / (np.linalg.norm(ch, axis=0) + 1e-6)
    F = slots - slots.mean(1, keepdims=True); F = F / (np.linalg.norm(F, axis=0) + .15)
    same = lambda L: float((F[:, :-L] * F[:, L:]).sum(0).mean() + .5 * (ch[:, :-L] * ch[:, L:]).sum(0).mean())
    meter = 3 if same(3) + same(6) > same(4) + same(8) + .06 else 4
    unit = lambda v: v / (np.linalg.norm(v) + 1e-9)
    new = np.array([0] + [1 - float(unit(ch[:, max(0, i - 2):i].mean(1)) @ unit(ch[:, i:i + 2].mean(1))) for i in range(1, len(b))])
    rel = lambda x: (x - x.mean()) / (x.mean() + .5 * x.std() + 1e-6)
    o = np.clip(1.6 * rel(new) + rel(slots[0]) - .5 * rel(slots[4]), -3, 3)
    # walk through the beats counting 1..meter; the count may restart (an edit, a new track) only when the music insists
    V, back = np.zeros(meter), np.zeros((len(b), meter), int)
    V[0] = o[0]
    for i in range(1, len(b)):
        go = np.roll(V, 1); src = np.roll(np.arange(meter), 1); top = int(np.argmax(V))
        jump = V[top] - 9 > go
        V = np.where(jump, V[top] - 9, go); back[i] = np.where(jump, top, src)
        V[0] += o[i]
    k, ones = int(np.argmax(V)), []
    for i in range(len(b) - 1, -1, -1):
        if k == 0:
            ones.append(i)
        k = back[i, k]
    return meter, np.array(ones[::-1])


def name(slot):
    return f"{slot // 4 + 1}{SUB[slot % 4]}"


def strong(r, meter, ones, sections):
    """Strength of every quarter beat; a slot counts when it is strong in most bars of a section."""
    b = r["beats"]
    if len(ones):
        ones = ones[ones + meter <= len(b)]
    if len(ones) < 2:
        return {"slots": [], "sections": [], "hits": []}
    step = np.diff(b, append=2 * b[-1] - b[-2])
    q = (b[:, None] + step[:, None] * np.arange(4) / 4)[ones[:, None] + np.arange(meter)].reshape(len(ones), meter * 4)
    s = np.minimum(np.maximum(.8 * _at(r["kick"], q), _at(r["attack"], q)), 1.3)
    s = s / (np.percentile(s.max(1), 75) + 1e-9)
    cut = .5

    def pattern(m):
        level, share = s[m].mean(0), (s[m] > cut).mean(0)
        return [{"slot": int(i), "beat": name(i), "strength": round(float(level[i]), 2), "in_bars": round(float(share[i]), 2)}
                for i in range(meter * 4) if share[i] >= .7 and level[i] > cut]
    per, hits, best = [], [], (0, [])
    for sec in sections:
        m = (q[:, 0] >= sec["start"] - .1) & (q[:, 0] < sec["end"] - .1)
        if not m.any():
            continue
        p = pattern(m); per.append({"start": sec["start"], "beats": [x["beat"] for x in p]})
        weight = m.sum() * sum(x["strength"] for x in p)
        best = max(best, (weight, p), key=lambda x: x[0])
        keep = {x["slot"] for x in p}
        for i in np.where(m)[0]:
            hits += [{"at": round(float(q[i, k]), 3), "beat": name(k), "strength": round(float(s[i, k]), 2), "repeats": k in keep}
                     for k in range(meter * 4) if s[i, k] > cut and (k in keep or s[i, k] > .9)]
    return {"slots": best[1], "sections": per, "hits": hits}


def chroma_of(y):
    z = librosa.resample(y, orig_sr=SR, target_sr=22050)
    h = librosa.effects.harmonic(z, margin=2) if len(z) > 4096 else z
    kw = dict(y=h, sr=22050, hop_length=1024, norm=None)
    c = librosa.feature.chroma_cqt(fmin=librosa.note_to_hz("C3"), n_octaves=4, **kw)
    b = librosa.feature.chroma_cqt(fmin=librosa.note_to_hz("C1"), n_octaves=2, **kw)
    e = librosa.feature.chroma_cens(y=h, sr=22050, hop_length=1024); n = min(c.shape[1], b.shape[1], e.shape[1])
    return np.sqrt(c[:, :n]), np.sqrt(b[:, :n]), e[:, :n], 22050 / 1024


def harmony(c, bass, cens, cfps, starts, end):
    """Chords per bar and the key. The key's home chord is played often and starts phrases; that settles relative keys."""
    T = np.zeros((24, 12))
    for i in range(12):
        T[i, [i, (i + 4) % 12, (i + 7) % 12]] = T[i + 12, [i, (i + 3) % 12, (i + 7) % 12]] = 1 / np.sqrt(3)
    edge = np.clip((np.append(starts, end) * cfps).astype(int), 0, c.shape[1])
    unit = lambda v: v / (np.linalg.norm(v) + 1e-9)
    loud = np.percentile(np.linalg.norm(c, axis=0), 90) + 1e-9
    sc, quiet = [], []
    for a, z in zip(edge[:-1], edge[1:]):
        m = c[:, a:max(a + 1, z)].mean(1); b = bass[:, a:max(a + 1, z)].mean(1); m2 = np.maximum(0, m - np.median(m))
        quiet.append(np.linalg.norm(m) < .08 * loud)
        sc.append(T @ unit(m2) + .25 * np.tile(unit(b), 2))
    sc = np.array(sc) if sc else np.zeros((0, 24))
    g = cens.mean(1)
    fit = np.array([np.mean([np.corrcoef(np.roll(p[m], i), g)[0, 1] for p in PROFILES]) for m in (0, 1) for i in range(12)])
    dia = np.zeros((24, 24))  # chords that belong to each key
    for i in range(12):
        for d, m in ((0, 0), (5, 0), (7, 0), (2, 1), (4, 1), (9, 1)):
            dia[i, (i + d) % 12 + 12 * m] = 1
        for d, m in ((0, 1), (5, 1), (7, 1), (7, 0), (3, 0), (8, 0), (10, 0)):
            dia[i + 12, (i + d) % 12 + 12 * m] = 1
    total = fit.copy()
    if len(sc) >= 4:
        first = sc.argmax(1); share = np.bincount(first, minlength=24) / len(first); ph = np.bincount(first[::4], minlength=24) / len(first[::4])
        total = fit + .35 * (dia @ share) + .3 * share + .45 * ph
    key = int(np.argmax(total)); rest = np.sort(total)[::-1]
    chords = ["-" if quiet[i] else NOTES[k % 12] + ("m" if k > 11 else "") for i, k in enumerate((sc + .15 * dia[key]).argmax(1))] if len(sc) else []
    second = int(np.argsort(total)[::-1][1])
    return chords, {"i": key % 12, "minor": key > 11, "fit": float(fit[key]), "lead": float(rest[0] - rest[1]), "second": f"{NOTES[second % 12]} {'minor' if second > 11 else 'major'}"}


def form(r, ones, S, freqs, sfps):
    """Section starts: the bars after which the next bars differ clearly from the last ones."""
    st = r["beats"][ones]
    if len(st) < 8:
        return [0.0, r["dur"]]
    edge = np.append(st, min(r["dur"], st[-1] + st[-1] - st[-2]))
    lv = librosa.amplitude_to_db(np.stack([S[(freqs >= lo) & (freqs < hi)].mean(0) for lo, hi in ((20, 80), (80, 250), (250, 1000), (1000, 4000), (4000, 9000), (9000, 17000))]), ref=np.max, top_db=60)
    cutb = lambda x, fps: np.stack([x[..., int(a * fps):max(int(a * fps) + 1, int(z * fps))].mean(-1) for a, z in zip(edge[:-1], edge[1:])], -1)
    F = np.vstack([cutb(lv, sfps) / 9, np.stack([cutb(np.minimum(r[k], 1.2), FPS) for k in ("kick", "snare", "hat")]) * 9])
    n = F.shape[1]; nov = np.zeros(n)
    for w in (4, 8):
        for i in range(2, n - 2):
            a, z = F[:, max(0, i - w):i], F[:, i:i + w]
            noise = np.sqrt((a.var(1) + z.var(1)) / 2 + .02)
            nov[i] += np.linalg.norm((a.mean(1) - z.mean(1)) / np.maximum(noise, .35)) / np.sqrt(len(F)) * min(1, a.shape[1] / w + .3, z.shape[1] / w + .3)
    out = []
    for i in np.argsort(nov)[::-1]:
        if nov[i] < 1.3:
            break
        if i >= 2 and nov[i] == nov[max(0, i - 2):i + 3].max() and all(abs(i - j) >= 4 for j in out):
            out.append(int(i))
    return [0.0] + [float(st[i]) for i in sorted(out)] + [r["dur"]]
