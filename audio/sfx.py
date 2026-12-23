"""Sound effects: knows the user's own library, finds the right sound, and makes it land on the frame.

  index                      read new and changed files of the folders in config/sfx.local.yaml (a few minutes the first time)
  find "<words>" [--kind K] [--seconds S] [--key "A minor"] [--count N]
  prepare <plan.json>        {"out": folder, "key": "A minor", "fps": 25, "sounds": [{"id": 12 | "file": path | "make": KIND, "at": seconds
                             where it must LAND, "seconds": length, "gain": dB, "pan": -1..1, "reverse": true, "why": ".."}]}
                             -> one ready WAV per sound with its timeline start and a free lane
  moments <study name>       where a studied track invites a sound, strongest first
Kinds that can be made here: riser, tonal riser, whoosh, impact, sub, swell. Nothing leaves this PC.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_k, "1")
import numpy as np
import soundfile as sf
import yaml
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, resample_poly, sosfilt

ROOT = Path(__file__).resolve().parent.parent
DATA, DB = ROOT / "logs" / "audio", ROOT / "logs" / "audio" / "sfx.sqlite"
SR, NOWIN = 48000, getattr(subprocess, "CREATE_NO_WINDOW", 0)
NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
EXT = {".wav", ".mp3", ".aif", ".aiff", ".flac", ".ogg", ".m4a"}
# first match wins; the file name is asked before its folders
KINDS = [("whoosh", r"w?hoosh|swoosh|swish|swipe|fly.?by|pass.?by|\bwhip"), ("sub", r"sub.?(drop|boom|bass|hit)|bass.?drop|\b808|\bsubs?\b"), ("braam", r"braa+m|\bbrass|\bhorns?\b"),
         ("riser", r"riser|\brise|uplift|build.?up|crescendo|tension.?up"), ("downer", r"downer|downlift|power.?down|\bfall"), ("swell", r"revers|swell|suck|rewind"),
         ("glitch", r"glitch|static|distort|datamosh|interference"), ("camera", r"camera|shutter|\bflash|polaroid|projector"),
         ("ui", r"click|button|\bui\b|notif|\bpops?\b|beep|\btick|typ(e|ing)|keyboard|toggle|\bding|menu|swipe"),
         ("impact", r"impact|\bhits?\b|boom|slam|thud|bang|stomp|explo|crash|\bstab|smash|thump"),
         ("chime", r"chime|\bbells?\b|sparkl|magic|shimmer|twinkl|glass"), ("heartbeat", r"heart.?beat"), ("crowd", r"crowd|cheer|applau|laugh|scream|audience|clap"),
         ("water", r"water|splash|bubble|\bdrip|\bpour|ocean|\bwaves?\b|\brain"), ("fire", r"\bfire|flame|ignit"), ("foley", r"foley|cloth|foot.?step|paper|leather|zip|\bdoor|jacket|kitchen|domestic"),
         ("vehicle", r"\bcars?\b|engine|\btrain|motor|plane|traffic"), ("weapon", r"\bguns?\b|weapon|sword|knife|blade|bullet|reload|combat|melee|flesh|punch"),
         ("animal", r"animal|monster|tiger|bird|\bdogs?\b|parrot|lion"), ("transition", r"transition"), ("drone", r"drone|\bpads?\b|texture|atmosph"),
         ("ambience", r"ambien|\broom|\bwind|nature|city|forest|\bnight|timelapse"), ("loop", r"\bbpm|\bloop|rhythm|drums?\b|percussion|pattern"), ("melody", r"riff|melod|piano|cello|violin|guitar|chord|tonal")]
KINDS = [(k, re.compile(r, re.I)) for k, r in KINDS]
SAME = {"swoosh": "whoosh", "swish": "whoosh", "boom": "impact", "hit": "impact", "slam": "impact", "thud": "impact", "buildup": "riser", "uplifter": "riser", "reverse": "swell", "click": "ui", "pop": "ui",
        "shutter": "camera", "bell": "chime", "bass": "sub", "horn": "braam", "atmosphere": "ambience", "footsteps": "foley", "explosion": "impact", "crash": "impact"}
TONAL = {"riser", "braam", "chime", "melody", "drone", "swell", "sub", "impact", "transition"}


# ---------- reading ----------
def read(path: str, seconds: float | None = None) -> np.ndarray:
    """-> (n, 2) at 48 kHz"""
    try:
        with sf.SoundFile(path) as f:
            y, sr = f.read(int(seconds * f.samplerate) if seconds else -1, dtype="float32", always_2d=True), f.samplerate
    except Exception:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, *(["-t", str(seconds)] if seconds else []), "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, creationflags=NOWIN)
        if not r.stdout:
            raise ValueError("Could not read " + path)
        return np.frombuffer(r.stdout, np.float32).reshape(-1, 2).copy()
    y = y[:, :2] if y.shape[1] > 1 else np.repeat(y, 2, 1)
    if sr != SR:
        g = np.gcd(SR, sr); y = resample_poly(y, SR // g, sr // g, axis=0).astype(np.float32)
    return y


def level(y, ms=20):
    n = SR // 1000 * 5
    e = (y ** 2).mean(1); e = e[:len(e) // n * n].reshape(-1, n).mean(1)
    return np.sqrt(np.maximum(uniform_filter1d(e.astype(np.float64), max(1, ms // 5), mode="constant"), 0)) if len(e) else np.zeros(1)


def measure(y: np.ndarray) -> dict:
    """The loudest sound in the file: where it starts and ends, where it lands, and its shape."""
    e = level(y); top = e.max()
    if top < 1e-5:
        return {}
    p = int(e.argmax()); on = e > top * 10 ** (-42 / 20); gap = 60  # 0.3 s of near silence ends it
    a = b = p
    while a > 0 and on[max(0, a - gap):a].any():
        a -= 1
    while b < len(on) - 1 and on[b + 1:b + 1 + gap].any():
        b += 1
    while a < p and not on[a]:
        a += 1
    while b > p and not on[b]:
        b -= 1
    where = (p - a) / max(1, b - a); L = (b - a + 1) * .005
    before = e[a:p + 1]; quick = p - a < 30 or before[max(0, len(before) - 24):][:6].mean() < .35 * top
    flat = np.mean(e[a:b + 1] > .4 * top) > .75 and L > 2
    shape = "bed" if flat else "hit" if quick and where < .45 else "rise" if where > .6 else "pass"
    land = p
    if quick:  # a hit lands on its attack, not on the fattest moment after it
        w = e[max(a, p - 24):p + 1]; land = max(a, p - 24) + int(np.argmax(np.diff(w, prepend=w[0]))) if len(w) > 2 else p
    m = y[a * 240:(b + 1) * 240].mean(1); m = m[max(0, (p - a) * 240 - SR // 2):][:SR]
    s = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2; f = np.fft.rfftfreq(len(m), 1 / SR); tot = s.sum() + 1e-12
    return {"start": round(a * .005, 3), "stop": round((b + 1) * .005, 3), "land": round(land * .005, 3), "shape": shape, "level": round(20 * np.log10(top), 1),
            "bright": round(float((s * f).sum() / tot)), "low": round(float(s[f < 120].sum() / tot), 2)}


# ---------- index ----------
def label(path: str) -> tuple[str | None, str | None]:
    """Note and mode when the pack writes them in the name or folder."""
    n = Path(path).stem
    m = re.search(r"(?:^|[\s(_\-])([A-G])([#b]?)(m|min|minor|maj|major)?(?:_[A-G][#b]?m?)?\)?$", n) or re.search(r"[\\/]Key of ([A-G])([#b]?)()", path)
    if not m:
        return None, None
    if not (m[2] or m[3]) and not re.search(r"\([A-G]\)$| - [A-G]$|\b(MAJ|MIN|Major|Minor)[ _]+[A-G]$", n) and not re.search(r"\((Major|Minor|Major_Minor)\)|Key of", path):
        return None, None  # "Dark Riser A" is take A, not the note
    note = m[1] + (m[2] or ""); near = path[-120:]
    mode = "minor" if (m[3] or "") in ("m", "min", "minor") else "major" if m[3] else "minor" if re.search(r"\(Minor\)|\bminor\b|\bMIN\b", near) else "major" if re.search(r"\(Major\)|\bmajor\b|\bMAJ\b", near) else None
    return FLAT.get(note, note), mode


def kind_of(rel: str, music) -> str:
    if any(re.search(m, rel.replace("\\", "/"), re.I) for m in music):
        return "music"
    clean = lambda s: re.sub(r"[_\-]+", " ", s)
    parts = rel.split(os.sep)
    for text in [clean(Path(parts[-1]).stem), *[clean(p) for p in parts[-2:0:-1]], clean(parts[0])]:
        for k, r in KINDS:
            if r.search(text):
                return k
    return "other"


def look(job):
    path, rel, music = job
    try:
        st = os.stat(path); kind = kind_of(rel, music); note, mode = label(path)
        try:
            dur = sf.info(path).duration
        except Exception:
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True, creationflags=NOWIN); dur = float(r.stdout.strip() or 0)
        if dur > 100 and kind not in ("ambience", "water", "drone"):
            kind = "music"
        m = {} if kind == "music" or dur <= 0 else measure(read(path, 45))
        return path, rel, kind, dur, note, mode, st.st_mtime, json.dumps(m)
    except Exception as e:
        return path, rel, "broken", 0, None, None, 0, json.dumps({"error": str(e)[:120]})


def db():
    DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB); c.execute("create table if not exists sound(id integer primary key, path text unique, rel text, kind text, dur real, note text, mode text, mtime real, m text)")
    return c


def index() -> dict:
    cfg, t0 = {}, time.time()
    for f in ("sfx.yaml", "sfx.local.yaml"):  # the second is this PC's own
        if (ROOT / "config" / f).exists():
            cfg.update(yaml.safe_load((ROOT / "config" / f).read_text(encoding="utf-8")) or {})
    if not cfg.get("folders"):
        raise SystemExit("No sound library yet: put your folders in config/sfx.local.yaml (see config/sfx.yaml)")
    c = db(); have = dict(c.execute("select path, mtime from sound")); jobs, seen, missing = [], set(), []
    for root in cfg["folders"]:
        if not os.path.isdir(root):
            missing.append(root); continue
        root = os.path.normpath(root)
        for d, _, names in os.walk(root):
            for n in names:
                if os.path.splitext(n)[1].lower() in EXT and not n.startswith("._"):
                    p = os.path.join(d, n); seen.add(p)
                    if have.get(p) != os.stat(p).st_mtime:
                        jobs.append((p, os.path.relpath(p, root), cfg.get("music", [])))
    n = 0
    if jobs:
        with ProcessPoolExecutor(min(10, max(2, (os.cpu_count() or 4) - 4))) as ex:
            for row in ex.map(look, jobs, chunksize=16):
                c.execute("insert into sound(path,rel,kind,dur,note,mode,mtime,m) values(?,?,?,?,?,?,?,?) on conflict(path) do update set rel=excluded.rel,kind=excluded.kind,dur=excluded.dur,note=excluded.note,mode=excluded.mode,mtime=excluded.mtime,m=excluded.m", row)
                n += 1
                if n % 500 == 0:
                    c.commit()
    for i, p, rel, dur, kind in c.execute("select id, path, rel, dur, kind from sound").fetchall():  # names are sorted again, in case the rules or music folders changed
        if kind != "broken":
            k = kind_of(rel, cfg.get("music", [])); k = "music" if dur > 100 and k not in ("ambience", "water", "drone") else k
            if k != "music" and kind == "music":
                k = kind  # it was never listened to
            c.execute("update sound set kind=?, note=?, mode=? where id=?", (k, *label(p), i))
    if not missing:  # an unplugged drive must not empty the index
        c.executemany("delete from sound where path=?", [(p,) for p in have if p not in seen])
    c.commit()
    return {"read": n, "seconds": round(time.time() - t0, 1), "missing_folders": missing, "kinds": dict(c.execute("select kind, count(*) from sound group by kind order by 2 desc"))}


# ---------- choosing ----------
def parse_key(s):
    m = re.match(r"\s*([A-Ga-g])([#b]?)\s*(m\b|min|minor)?", s or "")
    if not m:
        return None
    n = m[1].upper() + m[2]
    return NOTES.index(FLAT.get(n, n)), bool(m[3])


def shift_to(note, mode, key):
    """Smallest shift that puts a sound in the key: on the root or fifth, chords only with the same mode."""
    n, best = NOTES.index(note), None
    for step, name in ((0, "root"), (7, "fifth")):
        if name == "fifth" and mode and (mode == "minor") != key[1]:
            continue
        d = (key[0] + step - n) % 12; d = d - 12 if d > 6 else d
        if best is None or abs(d) < abs(best[0]):
            best = (d, name)
    return best


def find(query="", kind="", seconds=None, key="", count=8) -> dict:
    c = db(); q = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in ("a", "the", "sound", "effect", "sfx", "for", "of", "with", "and")]
    kind = SAME.get(kind.lower(), kind.lower()); names = {k for k, _ in KINDS}
    if not kind:
        kind = next((SAME.get(w, w) for w in q if SAME.get(w, w) in names), "")
    k, out = parse_key(key), []
    ask = {"deep": ("low", 1), "heavy": ("low", 1), "low": ("low", 1), "big": ("low", .6), "airy": ("bright", 1), "bright": ("bright", 1), "thin": ("bright", 1), "light": ("bright", .6), "soft": ("bright", -.6), "dark": ("bright", -1)}
    for i, path, rel, kd, dur, note, mode, m in c.execute("select id,path,rel,kind,dur,note,mode,m from sound where kind not in ('music','broken')"):
        m = json.loads(m)
        if not m:
            continue
        text = rel.lower(); s = 3.0 * (kd == kind) - 1.5 * bool(kind and kd != kind)
        stem = Path(rel).stem.lower()
        for w in q:
            w2 = w.rstrip("s")
            s += 2 if w2 in stem else 1 if w2 in text else 0
            if w in ask:
                what, sign = ask[w]; s += sign * (1.5 * m["low"] if what == "low" else np.clip(np.log2(max(m["bright"], 60) / 1500), -1.5, 1.5) * .7)
        if s <= 0:
            continue
        length = m["stop"] - m["start"]
        if seconds:
            s -= 1.6 * abs(np.log2(max(length, .05) / seconds))
        want = {"riser": "rise", "swell": "rise", "impact": "hit", "sub": "hit", "whoosh": "pass", "braam": "hit"}.get(kind)
        s += .8 * (m["shape"] == want) if want else 0
        row = {"id": i, "name": Path(rel).stem, "pack": rel.split(os.sep)[0], "kind": kd, "seconds": round(length, 2), "lands_at": round(m["land"] - m["start"], 2), "shape": m["shape"], "bright_hz": m["bright"], "low_share": m["low"]}
        if note:
            row["note"] = f"{note} {mode or ''}".strip()
        if k and note:
            if mode and kd != "sub" and (mode == "minor") != k[1]:
                s -= 2.5
            d = shift_to(note, mode, k); row["shift"] = d[0]; s += 1.5 - .4 * abs(d[0])
        elif k and kd in ("braam", "chime", "melody", "drone"):
            s -= .8  # pitched, but nobody wrote down where
        out.append((s, row))
    out.sort(key=lambda x: -x[0]); picks, packs = [], {}
    for s, row in out:  # not eight takes of one sound
        g = re.sub(r"[\d_\-\s()#]+|\b[a-g]b?m?\b", "", row["name"].lower())[:24]
        if packs.get(g, 0) < 1:
            packs[g] = 1; picks.append(row)
        if len(picks) >= count:
            break
    return {"kind": kind or None, "matches": len(out), "sounds": picks} if picks else {"kind": kind or None, "sounds": [], "note": "Nothing in the library fits; prepare can make: riser, tonal riser, whoosh, impact, sub, swell"}


# ---------- making ----------
def band(x, lo=None, hi=None, order=2):
    if lo and hi:
        return sosfilt(butter(order, [lo, hi], "band", fs=SR, output="sos"), x, axis=0)
    return sosfilt(butter(order, lo or hi, "high" if lo else "low", fs=SR, output="sos"), x, axis=0)


def sweep(x, f, q=1.2):
    """A band-pass whose centre follows f (Hz per sample), in short overlapping blocks."""
    n, out = 1024, np.zeros_like(x); win = np.hanning(2 * n)[:, None]
    fr = np.fft.rfftfreq(2 * n, 1 / SR)
    pad = np.vstack([np.zeros((n, x.shape[1])), x, np.zeros((2 * n, x.shape[1]))]); acc = np.zeros_like(pad)
    for i in range(0, len(pad) - 2 * n, n):
        c = f[min(max(0, i), len(f) - 1)]
        acc[i:i + 2 * n] += np.fft.irfft(np.fft.rfft(pad[i:i + 2 * n], axis=0) * np.exp(-.5 * (np.log2(np.maximum(fr, 10) / c) * q) ** 2)[:, None], axis=0) * win
    out[:] = acc[n:n + len(x)]
    return out


def make(kind: str, seconds: float, key) -> tuple[np.ndarray, float]:
    """-> sound, second where it lands"""
    kind = SAME.get(kind.lower(), kind.lower()); rng = np.random.default_rng(int(seconds * 1000) + len(kind)); root = 440 * 2 ** (((key[0] if key else 9) - 9) / 12 - 3)  # around 55 Hz
    root = root if root >= 41 else root * 2
    N = lambda s: int(s * SR)
    noise = lambda n: rng.normal(size=(n, 2)).astype(np.float32)
    if kind in ("riser", "tonal riser"):
        n = N(seconds); x = np.linspace(0, 1, n)[:, None]; y = sweep(noise(n), 300 * 2 ** (x[:, 0] * 4.7), 1.1) * x ** 1.7
        if kind == "tonal riser":
            t = np.arange(n) / SR; tone = 0
            for det in (-.004, 0, .005):
                f = root * 4 * 2 ** (x[:, 0] ** 1.4) * (1 + det); ph = 2 * np.pi * np.cumsum(f) / SR
                tone = tone + sum(np.sin(ph * h) / h for h in range(1, 7))
            y = y * .5 + (tone * (.75 + .25 * np.sin(2 * np.pi * np.cumsum(2 + 14 * x[:, 0] ** 2) / SR)))[:, None] * x ** 1.5 * .06
        y[-N(.012):] *= np.linspace(1, 0, N(.012))[:, None]
        return y, seconds - .012
    if kind == "whoosh":
        n = N(seconds); x = np.linspace(0, 1, n); p = .55; env = np.where(x < p, (x / p) ** 2.6, ((1 - x) / (1 - p)) ** 1.8)
        return sweep(noise(n), 350 + 3800 * env ** 1.2, .9) * env[:, None], p * seconds
    if kind == "sub":
        n = N(seconds); t = np.arange(n) / SR; f = root + root * np.exp(-t * 5)
        y = np.tanh(1.6 * np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.exp(-t * 3.2 / seconds) * np.minimum(1, t * 400)
        return np.repeat(y[:, None], 2, 1), 0.003
    if kind == "impact":
        n = N(seconds); t = np.arange(n) / SR; body = np.sin(2 * np.pi * np.cumsum(root + 3 * root * np.exp(-t * 28)) / SR) * np.exp(-t * 6)
        y = np.repeat(body[:, None], 2, 1) + band(noise(n), hi=2600) * np.exp(-t * 30)[:, None] * .7 + band(noise(n), 200, 3000) * np.exp(-t * 4.5 / max(seconds, .3))[:, None] * .1
        return np.tanh(1.4 * y) * np.minimum(1, t * 1500)[:, None], 0.001
    if kind == "swell":  # a reverse cymbal: bright noise and the key's root and fifth, sucked into the landing
        n = N(seconds); x = np.linspace(0, 1, n); t = np.arange(n) / SR
        tone = sum(np.sin(2 * np.pi * root * m * t) for m in (4, 6, 8, 12)) * .05
        y = (band(noise(n), 2500, 15000) * .5 + tone[:, None]) * (x ** 3.2)[:, None]; y[-N(.006):] *= np.linspace(1, 0, N(.006))[:, None]
        return y, seconds - .006
    raise ValueError(f"Cannot make {kind}. Can make: riser, tonal riser, whoosh, impact, sub, swell")


def bend(y, semis=0.0, stretch=1.0):
    if abs(semis) < .01 and abs(stretch - 1) < .005:
        return y
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-i", "-", "-af", f"rubberband=pitch={2 ** (semis / 12):.6f}:tempo={1 / stretch:.6f}:transients=crisp", "-f", "f32le", "-"],
                       input=y.astype(np.float32).tobytes(), capture_output=True, creationflags=NOWIN)
    if r.returncode or not r.stdout:
        raise ValueError("Could not tune this sound: " + r.stderr.decode(errors="ignore")[-200:])
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2).copy()


def note_of(y):
    """The note of an unlabelled sound, only when it is clearly pitched."""
    import librosa
    m = librosa.resample(y.mean(1), orig_sr=SR, target_sr=22050)[:22050 * 6]
    f, v, p = librosa.pyin(m, fmin=40, fmax=1200, sr=22050)
    if v is None or v.mean() < .5:
        return None
    n = 12 * np.log2(f[v] / 440) + 69
    return NOTES[int(round(np.median(n))) % 12] if np.median(np.abs(n - np.median(n))) < .4 else None


def one(s: dict, key, out: Path, k: int, rows, fps=None) -> dict:
    if s.get("at") is None:
        raise ValueError("needs at (the second it must land on)")
    info = {}
    if s.get("make"):
        kind = s["make"].lower(); y, land = make(kind, float(s.get("seconds") or {"impact": 1.5, "sub": 1.6, "whoosh": .7}.get(kind, 2)), key); name = "made " + kind
    else:
        if s.get("id"):
            row = rows(int(s["id"]))
            if not row:
                raise ValueError(f"no sound {s['id']} in the index")
            path, kind, note, mode = row
        else:
            path = s["file"]; kind, (note, mode) = kind_of(path, []), label(path)
        y = read(path, 60); m = measure(y)
        if not m:
            raise ValueError("this file is silent")
        name = Path(path).stem; a = int(m["start"] * SR); y = y[max(0, a - 96):int(m["stop"] * SR)]; land = m["land"] - m["start"]
        if s.get("reverse"):
            y = y[::-1].copy(); land = measure(y)["land"]
        semis = s.get("semitones")
        if semis is None and key and kind in TONAL:
            note = note or (note_of(y) if kind != "transition" else None)
            if note:
                semis, on = shift_to(note, mode, key); info["tuned"] = f"{note} to the {on} ({semis:+d})" if semis else f"already in key ({note})"
        want, have = s.get("seconds"), len(y) / SR
        stretch = 1.0
        if want:
            want = float(want)
            if have > want:  # keep the part that leads into the landing, or the attack and its tail
                cut = int((have - want) * SR)
                if land > .5 * have:
                    y = y[cut:]; land -= cut / SR
                else:
                    y = y[:len(y) - cut]
            elif have < want:
                stretch = min(want / have, 1.4)
        if semis or stretch != 1:
            y = bend(y, semis or 0, stretch); land = measure(y)["land"]
    n = len(y); fi, fo = min(n // 8, int((.25 if land > .6 else .001) * SR)), min(n // 4, int(.03 * SR if n / SR < .5 else .12 * SR))
    fo = min(fo, max(int(.004 * SR), n - int(land * SR)))  # never fade the landing itself
    if not s.get("make"):
        y[:fi] *= np.linspace(0, 1, fi)[:, None] if fi else 1
        y[n - fo:] *= np.linspace(1, 0, fo)[:, None] if fo else 1
    y = y / (level(y, 60).max() + 1e-9) * 10 ** ((-16 + float(s.get("gain") or 0)) / 20)  # every sound starts equally loud, so gain means the same for all
    pk = np.abs(y).max()
    if pk > .89:
        y = np.tanh(y / pk * 1.2) / np.tanh(1.2) * .89
    pan = float(s.get("pan") or 0)
    if pan:
        y = y * np.array([np.sqrt(1 - max(0, pan)), np.sqrt(1 + min(0, pan))])
    start = float(s["at"]) - land
    if start < 0:
        y = y[int(-start * SR):]; land += start; start = 0.0
    if fps:  # begin on a whole frame, so the app cannot nudge the landing
        gap = start - int(start * fps + 1e-6) / fps
        y = np.vstack([np.zeros((int(round(gap * SR)), 2), y.dtype), y]); start -= gap; land += gap
        whole = int(np.ceil(np.ceil(len(y) / SR * fps - 1e-6) / fps * SR)) + 8  # and end on one: apps cut off a last part of a frame
        y = np.vstack([y, np.zeros((whole - len(y), 2), y.dtype)])
    f = out / (f"{k:02d} " + re.sub(r"[^\w -]", "", name)[:40].strip() + ".wav")
    sf.write(f, y, SR, subtype="PCM_24")
    return {"file": str(f), "name": name, "kind": kind, "at": round(float(s["at"]), 3), "start": round(start, 3), "seconds": round(len(y) / SR, 3), "lands_after": round(land, 3), **info, **({"why": s["why"]} if s.get("why") else {})}


def prepare(plan: dict) -> dict:
    out = Path(plan["out"]); out.mkdir(parents=True, exist_ok=True); key = parse_key(plan.get("key", "")); c = db()
    rows = lambda i: c.execute("select path,kind,note,mode from sound where id=?", (i,)).fetchone()
    done, bad, lanes = [], [], []
    for k, s in enumerate(plan["sounds"], int(plan.get("first", 1))):
        try:
            done.append(one(s, key, out, k, rows, plan.get("fps")))
        except Exception as e:
            bad.append({"sound": k, "error": str(e)})
    for d in sorted(done, key=lambda d: d["start"]):
        i = next((i for i, end in enumerate(lanes) if end <= d["start"]), len(lanes))
        if i == len(lanes):
            lanes.append(0)
        lanes[i] = d["start"] + d["seconds"]; d["lane"] = i + 1
    return {"sounds": done, **({"failed": bad} if bad else {}), "lanes": len(lanes), "key": plan.get("key") or None}


def moments(name: str, count=14) -> dict:
    f = DATA / f"{name}.json"
    if not f.exists():
        raise SystemExit(f"No study called {name}. Run audio_study first. Known: " + ", ".join(p.stem for p in DATA.glob("*.json")))
    d = json.loads(f.read_text(encoding="utf-8")); a = d["audio"]
    if "strong_hits" not in a:
        raise SystemExit("This study was made by the old engine: run audio_study on the file again.")
    bar = a["beat_s"] * a["meter"]; rank = {"low": 0, "mid": 1, "high": 2, "peak": 3}; out = []
    built = lambda t: any(abs(r["end"] - t) < bar for r in a["risers"])
    down = np.array(a["downbeats"] or [0]); snap = lambda t: float(down[np.argmin(np.abs(down - t))])
    for p, s in zip(a["sections"], a["sections"][1:]):
        t, up = snap(s["start"]), rank[s["energy"]] - rank[p["energy"]]
        if up > 0:
            n = 4 if up > 1 and p["bars"] >= 8 else 2 if p["bars"] >= 4 else 1
            say = ([] if built(t) else [f"riser or swell, {round(n * bar, 2)} s ({n} bars), landing here"]) + ["impact with sub" if up > 1 else "impact"]
            out.append({"at": round(t, 3), "weight": 2 + up, "what": f"energy goes {p['energy']} to {s['energy']}" + (" (the track has its own riser)" if built(t) else ""), "try": say})
        elif up < 0:
            out.append({"at": round(t, 3), "weight": 1 - up * .5, "what": f"energy falls {p['energy']} to {s['energy']}", "try": ["downer or sub with a long tail", "or leave it empty"]})
    for q in a["negative_space"]["quiet"]:
        if q["end"] < a["duration"] - 1:
            out.append({"at": round(q["end"], 3), "weight": 3, "what": f"silence of {round(q['end'] - q['start'], 2)} s ends", "try": [f"swell of {round(min(q['end'] - q['start'], bar), 2)} s into it, or keep the silence"]})
    for e in a["entries"]:
        if all(abs(e["at"] - o["at"]) > bar for o in out):
            out.append({"at": e["at"], "weight": 2, "what": f"something big enters (+{e['rise_db']} dB)", "try": ["short swell into it"]})
    out.sort(key=lambda o: -o["weight"]); out = sorted(out[:count], key=lambda o: o["at"])
    return {"key": a["key"]["key"], "tempo_bpm": a["tempo_bpm"], "bar_s": round(bar, 3), "moments": out, "strong_beats": [x["beat"] for x in a["strong_hits"]["slots"]],
            "rule": "Candidates, not orders: use the few that serve the picture. Whooshes come from movement in the shots, not from this list."}


def main():
    ap = argparse.ArgumentParser(prog="sfx"); sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("index"); f = sp.add_parser("find"); f.add_argument("query", nargs="?", default=""); f.add_argument("--kind", default=""); f.add_argument("--seconds", type=float); f.add_argument("--key", default=""); f.add_argument("--count", type=int, default=8)
    p = sp.add_parser("prepare"); p.add_argument("plan"); m = sp.add_parser("moments"); m.add_argument("study")
    a = ap.parse_args()
    r = index() if a.cmd == "index" else find(a.query, a.kind, a.seconds, a.key, a.count) if a.cmd == "find" else prepare(json.loads(Path(a.plan).read_text(encoding="utf-8"))) if a.cmd == "prepare" else moments(a.study)
    sys.stdout.reconfigure(encoding="utf-8"); sys.stdout.write(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
