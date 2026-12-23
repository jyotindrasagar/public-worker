"""Audio engine: studies the music and sound of an audio or video file, on demand only.

Runs in its own environment (audio/.venv) and only when called, so nothing heavy stays loaded.
Everything is measured on this PC: no audio leaves the machine.

  study <file> [--style NAME] [--name NAME]
      tempo (and where it changes), beats and bars, the strong hits that repeat, key (with Camelot
      code), chords per bar, sections (music.py),
      energy / brightness / band levels per beat, drums (kick, snare, hi-hat density),
      negative space, risers, drops, hits, possible whooshes; for a video also the cuts and how
      they sit against the music. Writes Learned/Audio/Studies/<name>.md (readable) and
      logs/audio/<name>.json (all numbers). Prints a JSON summary.
  pitch <file> [--key "F# minor"]
      the main note of a sound effect, and the semitone shift that puts it on the key's
      root, fifth or octave (see Learned/Audio/Sound design/Tonal sound effects.md).
"""

from __future__ import annotations

import argparse
import warnings
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import librosa

import music

warnings.filterwarnings("ignore", message=".*divide.*")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from worker_module.workspace import learned  # noqa: E402

VAULT = learned("notes")
STUDIES = VAULT / "Audio" / "Studies"
DATA = ROOT / "logs" / "audio"
SR = music.SR
HOP = 1024
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NOTES = music.NOTES
CAMELOT_MAJ = {11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7, 0: 8, 7: 9, 2: 10, 9: 11, 4: 12}
CAMELOT_MIN = {8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7, 9: 8, 4: 9, 11: 10, 6: 11, 1: 12}


# ---------- loading ----------
def probe(src: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(src)],
                       capture_output=True, text=True, creationflags=NOWIN)
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    fps = None
    if v and v.get("avg_frame_rate", "0/0") != "0/0":
        n, m = v["avg_frame_rate"].split("/"); fps = float(n) / float(m) if float(m) else None
    return {"duration": float(d.get("format", {}).get("duration") or 0), "has_audio": a is not None,
            "has_video": v is not None and fps is not None and fps < 200, "fps": fps}


def load(src: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True, creationflags=NOWIN)
    if r.returncode != 0 or not r.stdout:
        raise SystemExit("Could not read audio from " + str(src) + ": " + r.stderr.decode(errors="ignore")[-300:])
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def tc(s: float) -> str:
    m, x = divmod(max(0.0, s), 60)
    return f"{int(m)}:{x:05.2f}"


def db(x):
    return 20 * np.log10(np.maximum(x, 1e-6))


# ---------- music ----------
def key_of(k: dict) -> dict:
    i, minor = k["i"], k["minor"]
    cam = (CAMELOT_MIN[i], "A") if minor else (CAMELOT_MAJ[i], "B")
    return {"key": f"{NOTES[i]} {'minor' if minor else 'major'}", "tonic": NOTES[i], "mode": "minor" if minor else "major", "camelot": f"{cam[0]}{cam[1]}",
            "relative": f"{NOTES[(i + 3) % 12]} major" if minor else f"{NOTES[(i + 9) % 12]} minor",
            "confidence": round(k["lead"], 3), "correlation": round(k["fit"], 3), "runner_up": k["second"]}


def runs(mask: np.ndarray, times: np.ndarray, min_len: float) -> list[tuple[float, float]]:
    out, start = [], None
    for k, on in enumerate(mask):
        if on and start is None:
            start = k
        if (not on or k == len(mask) - 1) and start is not None:
            end = k if not on else k + 1
            a, b = times[start], times[min(end, len(times) - 1)]
            if b - a >= min_len:
                out.append((float(a), float(b)))
            start = None
    return out


def study_audio(y: np.ndarray) -> dict:
    dur = len(y) / SR
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=SR, n_fft=2048)
    ft = librosa.frames_to_time(np.arange(S.shape[1]), sr=SR, hop_length=HOP)
    rms = librosa.feature.rms(S=S)[0]
    cent = librosa.feature.spectral_centroid(S=S, sr=SR)[0]
    flat = librosa.feature.spectral_flatness(S=S)[0]
    onset = librosa.onset.onset_strength(S=librosa.amplitude_to_db(S, ref=np.max), sr=SR)

    # tempo, beats, bars (music.py)
    rh = music.rhythm(y)
    chroma, bass, cens, cfps = music.chroma_of(y)
    meter, ones = music.bars(rh, chroma + bass, cfps)
    tempo, bt = rh["bpm"], rh["beats"]
    beats = np.clip((bt * SR / HOP).astype(int), 0, S.shape[1] - 1)

    # band energy (frame level)
    def band(lo, hi):
        m = (freqs >= lo) & (freqs < hi)
        return S[m].sum(axis=0)
    bands = {"sub": band(20, 60), "bass": band(60, 250), "mids": band(250, 2000), "highs": band(6000, 16000)}
    kick_env = np.maximum(0, np.diff(band(40, 120), prepend=0))
    snare_env = np.maximum(0, np.diff(band(150, 400) + 0.5 * band(2000, 5000), prepend=0))
    hat_env = np.maximum(0, np.diff(band(7000, 16000), prepend=0))

    def hits(env, pct, wait):
        env = env / (np.percentile(env, 99.5) + 1e-9)
        pk = librosa.util.peak_pick(env, pre_max=3, post_max=3, pre_avg=12, post_avg=12, delta=max(0.12, float(np.percentile(env, pct))), wait=wait)
        return librosa.frames_to_time(pk, sr=SR, hop_length=HOP)
    kicks, snares, hats = hits(kick_env, 93, 7), hits(snare_env, 93, 7), hits(hat_env, 88, 3)

    beat_len = float(np.median(np.diff(bt))) if len(bt) > 1 else 0.5
    downbeats = bt[ones]

    # per-beat curves
    bf = np.clip(beats, 0, S.shape[1] - 1)
    seg = list(bf) + [S.shape[1]]
    def per_beat(x):
        return np.array([float(x[a:max(a + 1, b)].mean()) for a, b in zip(seg[:-1], seg[1:])]) if len(bf) else np.array([])
    e_beat, c_beat = db(per_beat(rms)), per_beat(cent)
    band_beat = {k: db(per_beat(v)) for k, v in bands.items()}

    # key and chords
    chords, k = music.harmony(chroma, bass, cens, cfps, downbeats, dur)
    key = key_of(k)
    prog = []
    for c in chords:
        if not prog or prog[-1][0] != c:
            prog.append([c, 1])
        else:
            prog[-1][1] += 1

    # sections
    sect_times = music.form(rh, ones, S, freqs, SR / HOP)
    e_frame = db(rms)
    sections = []
    for a, b in zip(sect_times[:-1], sect_times[1:]):
        m = (ft >= a) & (ft < b)
        hm = (hats >= a) & (hats < b)
        nd = int(((downbeats >= a - 0.05) & (downbeats < b - 0.05)).sum()) if len(downbeats) else 0
        bars = nd if nd >= 1 else ((b - a) / (beat_len * meter) if beat_len else 0)
        sections.append({"start": round(a, 2), "end": round(b, 2), "bars": round(bars, 1),
                         "loudness_db": round(float(e_frame[m].mean()), 1) if m.any() else None,
                         "brightness_hz": round(float(cent[m].mean())) if m.any() else None,
                         "kicks_per_bar": round(float(((kicks >= a) & (kicks < b)).sum() / bars), 1) if bars else None,
                         "hats_per_beat": round(float(hm.sum() / (bars * meter)), 2) if bars else None})
    # energy as felt: level, how hard and often things hit, and brightness; compared inside this file
    if sections:
        env = np.minimum(rh["attack"], 1.3)
        hit = [float(np.sqrt(env[int(s["start"] * music.FPS):max(int(s["end"] * music.FPS), int(s["start"] * music.FPS) + 1)].mean())) for s in sections]
        def spread(v):
            v = np.array([x or 0 for x in v], float); return (v - v.min()) / (np.ptp(v) + 1e-9)
        loud = np.array([max(s["loudness_db"] if s["loudness_db"] is not None else -60, float(np.median(e_frame)) - 20) for s in sections])
        score = .5 * spread(loud) + .38 * spread(hit) + .12 * spread([s["brightness_hz"] for s in sections])
        for s, x in zip(sections, score / (score.max() + 1e-9)):
            s["energy"] = "peak" if x > .88 else "high" if x > .66 else "mid" if x > .4 else "low"

    strong = music.strong(rh, meter, ones, sections)

    # negative space: quiet stretches and sudden bar-level drops
    floor = np.median(e_frame)
    quiet = runs(e_frame < floor - 18, ft, 0.25)
    drops = []
    if len(e_beat) > 12:
        for i in range(8, len(e_beat) - 2):
            before, now = e_beat[i - 8:i].mean(), e_beat[i:i + 2].mean()
            if before - now > 9 and (not drops or bt[i] - drops[-1]["at"] > 4):
                drops.append({"at": round(float(bt[i]), 2), "fall_db": round(float(before - now), 1)})
    # energy returns (the "drop" in the EDM sense, or any big entry)
    entries = []
    if len(e_beat) > 12:
        for i in range(4, len(e_beat) - 4):
            before, after = e_beat[i - 4:i].mean(), e_beat[i:i + 4].mean()
            if after - before > 6 and (not entries or bt[i] - entries[-1]["at"] > 4):
                entries.append({"at": round(float(bt[i]), 2), "rise_db": round(float(after - before), 1),
                                "on_downbeat": bool(len(downbeats) and np.min(np.abs(downbeats - bt[i])) < beat_len / 3)})

    # risers: brightness and loudness climbing together for >= 1 bar into an entry or section start
    risers = []
    targets = sorted({e["at"] for e in entries} | {s["start"] for s in sections[1:]})
    sm = lambda x: np.convolve(x, np.ones(2) / 2, mode="same") if len(x) > 2 else x
    ce, cc = sm(e_beat), sm(c_beat)
    for t in targets:
        i = int(np.argmin(np.abs(bt - t))) if len(bt) else 0
        best = None
        for n in (16, 8, 4):
            a = i - n
            if a < 0:
                continue
            x = np.arange(n)
            ok_e = np.corrcoef(x, ce[a:i])[0, 1] if np.std(ce[a:i]) > 0 else 0
            ok_c = np.corrcoef(x, cc[a:i])[0, 1] if np.std(cc[a:i]) > 0 else 0
            if ok_e > .7 and ok_c > .6 and ce[i - 1] - ce[a] > 3:
                best = (a, n, ok_e, ok_c)
                break
        if best:
            a, n, _, _ = best
            risers.append({"start": round(float(bt[a]), 2), "end": round(float(bt[i]), 2), "beats": n,
                           "loudness_gain_db": round(float(ce[i - 1] - ce[a]), 1),
                           "brightness_gain_hz": round(float(cc[i - 1] - cc[a]))})

    # hits: very strong broadband transients
    on_n = onset / (onset.max() + 1e-9)
    pk = librosa.util.peak_pick(on_n, pre_max=10, post_max=10, pre_avg=20, post_avg=20, delta=0.25, wait=20)
    hit_t = []
    for p in pk:
        if on_n[p] > np.percentile(on_n, 99) and e_frame[min(p + 3, len(e_frame) - 1)] - e_frame[max(p - 6, 0)] > 6:
            hit_t.append(round(float(ft[p]), 2))

    # possible whooshes: short noisy swells (high flatness, rise then fall within 0.2-1.2 s)
    wh = []
    noisy = (flat > max(0.25, np.percentile(flat, 90))) & (e_frame > floor - 12)
    for a, b in runs(noisy, ft, 0.2):
        if b - a <= 1.2:
            wh.append({"start": round(a, 2), "end": round(b, 2)})

    # hi-hat subdivision
    hat_div = None
    if len(hats) > 8 and beat_len:
        d = np.diff(hats); d = d[(d > beat_len / 8) & (d < beat_len * 1.1)]
        if len(d):
            r = beat_len / np.median(d)
            hat_div = "1/16" if r > 3.2 else "triplets" if r > 2.6 else "1/8" if r > 1.6 else "1/4"

    return {
        "duration": round(dur, 2), "tempo_bpm": round(tempo, 2),
        "steady": rh["steady"], "tempo_map": rh["tempo_map"], "meter": meter, "strong_hits": strong, "beat_s": round(beat_len, 4), "beats": [round(float(t), 3) for t in bt],
        "downbeats": [round(float(t), 3) for t in downbeats], "key": key,
        "chords_per_bar": chords, "progression": [f"{c} x{n}" for c, n in prog[:40]],
        "sections": sections, "negative_space": {"quiet": [{"start": round(a, 2), "end": round(b, 2)} for a, b in quiet], "energy_drops": drops},
        "entries": entries, "risers": risers, "hits": hit_t, "possible_whooshes": wh[:40],
        "drums": {"kicks": len(kicks), "snares": len(snares), "hats": len(hats), "hat_subdivision": hat_div,
                  "kick_times": [round(float(t), 3) for t in kicks], "snare_times": [round(float(t), 3) for t in snares]},
        "loudness": {"median_db": round(float(floor), 1), "peak_db": round(float(e_frame.max()), 1),
                     "range_db": round(float(np.percentile(e_frame, 95) - np.percentile(e_frame, 10)), 1)},
        "energy_per_beat_db": [round(float(x), 1) for x in e_beat],
        "brightness_per_beat_hz": [round(float(x)) for x in c_beat],
        "bands_per_beat_db": {k: [round(float(x), 1) for x in v] for k, v in band_beat.items()},
    }


# ---------- video cuts against the music ----------
def cuts(src: Path, fps: float) -> list[float]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-an", "-vf", "scale=320:-2,select='gt(scene,0.30)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True, creationflags=NOWIN)
    return [round(float(m), 3) for m in re.findall(r"pts_time:([\d.]+)", r.stderr)]


def cuts_vs_music(c: list[float], a: dict, fps: float) -> dict:
    if not c:
        return {"cuts": 0}
    bt, dbt = np.array(a["beats"]), np.array(a["downbeats"])
    tol = max(2 / fps, 0.06)
    near = lambda t, g: len(g) and float(np.min(np.abs(g - t))) <= tol
    on_beat = sum(1 for t in c if near(t, bt))
    on_down = sum(1 for t in c if near(t, dbt))
    kk = np.array(a["drums"].get("kick_times", []))
    snares = np.array(a["drums"].get("snare_times", []))
    strong = np.array([h["at"] for h in a["strong_hits"]["hits"]])
    shots = np.diff([0.0] + c + [a["duration"]])
    in_beats = shots / a["beat_s"] if a["beat_s"] else shots
    per_section = []
    for s in a["sections"]:
        n = sum(1 for t in c if s["start"] <= t < s["end"])
        per_section.append({"start": s["start"], "end": s["end"], "energy": s.get("energy"), "cuts": n,
                            "cuts_per_bar": round(n / s["bars"], 2) if s["bars"] else None})
    after_gap = []
    for q in a["negative_space"]["quiet"] + [{"start": d["at"], "end": d["at"]} for d in a["negative_space"]["energy_drops"]]:
        w0, w1 = q["end"], q["end"] + 6 * a["beat_s"]
        after_gap.append({"gap_end": q["end"], "cuts_next_6_beats": sum(1 for t in c if w0 <= t < w1)})
    # do cuts get faster when the music is louder? (correlation of cut count vs energy, per bar)
    corr = None
    if len(dbt) > 4:
        e = np.array(a["energy_per_beat_db"]); bars = []
        for i in range(len(dbt) - 1):
            n = sum(1 for t in c if dbt[i] <= t < dbt[i + 1])
            ei = e[(bt >= dbt[i]) & (bt < dbt[i + 1])] if len(e) == len(bt) else []
            if len(ei):
                bars.append((n, float(np.mean(ei))))
        if len(bars) > 4 and np.std([b[0] for b in bars]) > 0:
            corr = round(float(np.corrcoef([b[0] for b in bars], [b[1] for b in bars])[0, 1]), 2)
    rnd = np.round(in_beats * 2) / 2
    vals, cnt = np.unique(rnd, return_counts=True)
    common = sorted(zip(cnt, vals), reverse=True)[:6]
    return {"cuts": len(c), "cut_times": c, "on_beat_share": round(on_beat / len(c), 2), "on_downbeat_share": round(on_down / len(c), 2),
            "on_strong_hit_share": round(sum(1 for t in c if near(t, strong)) / len(c), 2), "on_kick": sum(1 for t in c if near(t, kk)), "on_snare": sum(1 for t in c if near(t, snares)),
            "shot_beats": {"median": round(float(np.median(in_beats)), 2), "shortest": round(float(in_beats.min()), 2),
                           "longest": round(float(in_beats.max()), 2), "most_common": [("under 1/2 beat" if v == 0 else f"{v:g} beats") + f" x{n}" for n, v in common]},
            "cuts_vs_energy": corr, "per_section": per_section, "after_negative_space": after_gap}


# ---------- note ----------
def write_note(name: str, src: Path, meta: dict, a: dict, v: dict | None, style: str) -> Path:
    k = a["key"]
    tm = a["tempo_map"]
    L = [f"---\nname: {name}\ntags: [audio, study{', ' + style if style else ''}]\nsource: {src.name}\nstudied: {time.strftime('%Y-%m-%d')}\n---",
         f"# {name}\n", f"Study of `{src.name}` by the [[Audio engine]]. Lessons go to [[Audio brain]]"
         + (f" and [[{style}]]" if style else "") + ". Raw numbers: `logs/audio/" + name + ".json`.\n",
         "## Sound",
         f"- **Length** {tc(a['duration'])} · **Tempo** {a['tempo_bpm']} BPM (beat {a['beat_s']} s, {a['meter']}/4, bar {round(a['beat_s'] * a['meter'], 2)} s"
         + (f", {round(meta['fps'] * a['beat_s'], 2)} frames per beat at {meta['fps']:g} fps" if meta.get("fps") else "") + ")"
         + (" · **tempo changes:** " + ", ".join(f"{tc(x['start'])} {x['bpm']}" for x in tm) if len(tm) > 1 else "" if a["steady"] > .8 else " · played live, not on a fixed grid"),
         f"- **Key** {k['key']} ({k['camelot']}, relative {k['relative']}; confidence {k['confidence']}, runner-up {k['runner_up']})",
         f"- **Progression** (per bar): {' · '.join(a['progression'][:16]) or 'not clear'}",
         f"- **Drums** {a['drums']['kicks']} kicks, {a['drums']['snares']} snares, {a['drums']['hats']} hat hits; hats move in {a['drums']['hat_subdivision'] or '?'}",
         f"- **Loudness** median {a['loudness']['median_db']} dB, range {a['loudness']['range_db']} dB\n",
         "## Sections", "| From | To | Bars | Energy | Kicks/bar | Hats/beat |", "|---|---|---|---|---|---|"]
    for s in a["sections"]:
        L.append(f"| {tc(s['start'])} | {tc(s['end'])} | {s['bars']} | {s.get('energy')} | {s['kicks_per_bar']} | {s['hats_per_beat']} |")
    sh = a["strong_hits"]
    L += ["", "## Strong hits (louder than the rest and repeating: cut on these)",
          "- **Main pattern:** " + (" · ".join(x["beat"] for x in sh["slots"]) or "none clear") + "  (1e = a quarter beat after 1, 1& = half, 1a = just before 2)",
          "- **By section:** " + ("; ".join(f"{tc(x['start'])} {' '.join(x['beats']) or 'free, follow the vocal'}" for x in sh["sections"]) or "none"),
          f"- Every hit with its time and strength: `strong_hits.hits` in the raw numbers ({len(sh['hits'])})"]
    ns = a["negative_space"]
    L += ["", "## Negative space, builds and hits",
          "- **Quiet stretches:** " + (", ".join(f"{tc(q['start'])}–{tc(q['end'])}" for q in ns["quiet"]) or "none"),
          "- **Energy drops:** " + (", ".join(f"{tc(d['at'])} (−{d['fall_db']} dB)" for d in ns["energy_drops"]) or "none"),
          "- **Big entries:** " + (", ".join(f"{tc(e['at'])} (+{e['rise_db']} dB{', on the downbeat' if e['on_downbeat'] else ''})" for e in a["entries"]) or "none"),
          "- **Risers:** " + (", ".join(f"{tc(r['start'])}→{tc(r['end'])} ({r['beats']} beats, +{r['loudness_gain_db']} dB)" for r in a["risers"]) or "none"),
          "- **Hits:** " + (", ".join(tc(h) for h in a["hits"][:20]) or "none"),
          "- **Possible whooshes:** " + (", ".join(tc(w["start"]) for w in a["possible_whooshes"][:20]) or "none")]
    if v and v.get("cuts"):
        sb = v["shot_beats"]
        L += ["", "## How the cuts follow the music",
              f"- {v['cuts']} cuts · {int(v['on_beat_share'] * 100)}% on a beat · {int(v['on_downbeat_share'] * 100)}% on a bar's first beat · {int(v['on_strong_hit_share'] * 100)}% on strong hits · {v['on_kick']} on kicks, {v['on_snare']} on snares",
              f"- Shot length in beats: median {sb['median']}, {sb['shortest']}–{sb['longest']}; most common {', '.join(sb['most_common'])}",
              f"- Cuts vs loudness per bar: correlation {v['cuts_vs_energy']} (1 = cuts get faster exactly as the music gets louder)",
              "- Per section: " + "; ".join(f"{tc(p['start'])} {p['energy']}: {p['cuts_per_bar']} cuts/bar" for p in v["per_section"]),
              "- After negative space: " + ("; ".join(f"{tc(g['gap_end'])}: {g['cuts_next_6_beats']} cuts in the next 6 beats" for g in v["after_negative_space"][:12]) or "no gaps")]
    STUDIES.mkdir(parents=True, exist_ok=True)
    p, head = STUDIES / f"{name}.md", "## What this teaches"
    old = p.read_text(encoding="utf-8") if p.exists() else ""  # studied again: the lessons written here stay
    L += ["", head + old.split(head, 1)[1].rstrip() if head in old else head + "\n_Filled in by the lead or the user: what holds beyond this file goes to [[Audio brain]]._", ""]
    p.write_text("\n".join(L), encoding="utf-8")
    return p


def safe(s: str) -> str:
    return re.sub(r"[^\w .()-]+", "_", s).strip()[:80] or "study"


def cmd_study(args) -> dict:
    src = Path(args.file).expanduser().resolve()
    if not src.exists():
        raise SystemExit("No such file: " + str(src))
    meta = probe(src)
    if not meta["has_audio"]:
        raise SystemExit("This file has no audio.")
    t0 = time.time()
    a = study_audio(load(src))
    v = None
    if meta["has_video"] and not args.no_video:
        v = cuts_vs_music(cuts(src, meta["fps"]), a, meta["fps"])
    name = safe(args.name or src.stem)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / f"{name}.json").write_text(json.dumps({"source": str(src), "meta": meta, "audio": a, "video": v}, indent=1), encoding="utf-8")
    note = write_note(name, src, meta, a, v, args.style)
    return {"note": str(note.relative_to(VAULT)).replace("\\", "/"), "data": str(DATA / f"{name}.json"), "seconds": round(time.time() - t0, 1),
            "tempo_bpm": a["tempo_bpm"], "meter": a["meter"], "tempo_map": a["tempo_map"], "strong_beats": [x["beat"] for x in a["strong_hits"]["slots"]], "key": a["key"]["key"], "camelot": a["key"]["camelot"],
            "sections": [{k: s[k] for k in ("start", "end", "bars", "energy")} for s in a["sections"]],
            "entries": a["entries"], "risers": a["risers"], "negative_space": a["negative_space"], "hits": a["hits"][:20],
            "cuts": None if not v else {k: v[k] for k in v if k not in ("cut_times", "per_section", "after_negative_space")}}


def parse_key(s: str) -> tuple[int, str] | None:
    m = re.match(r"\s*([A-Ga-g])([#b]?)\s*(m|min|minor|maj|major)?", s or "")
    if not m:
        return None
    i = NOTES.index(m.group(1).upper()) + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)
    return i % 12, "minor" if (m.group(3) or "").startswith("m") and m.group(3) not in ("maj", "major") else "major"


def cmd_pitch(args) -> dict:
    y = load(Path(args.file))
    f0, vf, _ = librosa.pyin(y, fmin=40, fmax=2000, sr=SR)
    f = f0[vf] if vf is not None and np.any(vf) else np.array([])
    if not len(f):
        chroma = librosa.feature.chroma_cqt(y=y, sr=SR).mean(axis=1)
        note, tonal = int(np.argmax(chroma)), False
        hz = None
    else:
        hz = float(np.median(f)); midi = librosa.hz_to_midi(hz); note, tonal = int(round(midi)) % 12, True
    out = {"note": NOTES[note], "hz": round(hz, 1) if hz else None, "clearly_tonal": tonal}
    k = parse_key(args.key) if args.key else None
    if k:
        root = k[0]; opts = []
        for label, tgt in (("root", root), ("fifth", (root + 7) % 12), ("third", (root + (3 if k[1] == "minor" else 4)) % 12)):
            d = (tgt - note) % 12; d = d - 12 if d > 6 else d
            opts.append({"to": label, "note": NOTES[tgt], "shift_semitones": d, "speed_ratio": round(2 ** (d / 12), 4)})
        out["fit_to"] = f"{NOTES[root]} {k[1]}"; out["options"] = sorted(opts, key=lambda o: abs(o["shift_semitones"]))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="audio")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("study"); s.add_argument("file"); s.add_argument("--style", default=""); s.add_argument("--name", default=""); s.add_argument("--no-video", action="store_true")
    p = sp.add_parser("pitch"); p.add_argument("file"); p.add_argument("--key", default="")
    a = ap.parse_args(argv)
    r = cmd_study(a) if a.cmd == "study" else cmd_pitch(a)
    sys.stdout.write(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
