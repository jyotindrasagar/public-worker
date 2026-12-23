"""Study a video's style (for reference only, not for the editing workspace).

  1. Source: a local file, or a link (downloaded with yt-dlp) into the folder the user names.
  2. Metadata (ffprobe): duration, frame rate, frame count, resolution, aspect ratio.
  3. Cuts: ffmpeg scene-change score on every frame (GPU decode), so each cut has a time and a
     frame number; shot lengths and pacing come from these.
  4. Frames: never more than 5 per second. Videos up to 40 s: 5 frames/s. Longer: the first
     frame of every shot, plus more frames inside long shots. Near-identical frames are
     deleted. Every kept frame is named and listed with its source frame number and time.
  5. Colour: dominant colours per frame and for the whole video (measured, not guessed).
  6. Audio: loudness, quiet stretches, a tempo estimate, how much of the video has sound.
  7. Look: local Qwen 3.5 (vision) describes every kept frame as structured data: shot type,
     people vs graphics share of the screen, text and font style, borders and outlines...
  8. Style guide: Qwen 3.5 condenses it all into study.md; everything is also in study.json.

Everything stays on this PC. Models run one at a time through the GPU lease.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image

import llm

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_FPS = 5
SHORT_VIDEO_S = 40
SCENE_MIN, SCENE_MAX = 0.08, 0.30   # cut bar: 4x the video's own busiest-motion level, within these
LONG_SHOT_STEP_S = 2.0        # inside long shots of long videos: one frame every this many seconds
DUP_DIFF = 4.0                # mean grey difference (0-255) below which a frame is a duplicate
MAX_VISION_FRAMES = 150       # cap on frames sent to the vision model (evenly sampled)

FRAME_PROMPT = """You are studying one frame of a video to learn its visual editing style.
Reply with JSON only, using exactly these keys:
{"shot": "extreme close-up|close-up|medium|wide|extreme wide|screen recording|graphic only|other",
 "people_count": 0,
 "people_screen_pct": 0,
 "graphics_screen_pct": 0,
 "graphics": "what graphics/overlays/stickers/icons/b-roll elements are on screen, or none",
 "text_on_screen": "the exact on-screen text, or none",
 "text_style": "font look (serif/sans/handwritten/display), weight, case, colour, outline or stroke, shadow, background box, position; or none",
 "borders_outlines": "frames, borders, outlines, rounded corners, split screens; or none",
 "layout": "where things sit in the frame, safe margins, split/grid, letterboxing",
 "background": "short description",
 "lighting_colour_mood": "short description",
 "notable": "anything distinctive about this frame's style"}
Percentages are rough shares of the screen area (0-100)."""

GUIDE_PROMPT = """Below is measured data and per-frame notes from one video. Write a concise style
guide in Markdown that an editor could follow to reproduce this video's look and pacing.
Sections: Format & framing, Pacing & cuts, People vs graphics, Text & typography, Graphics &
overlays, Borders/outlines/layout, Colour & lighting, Audio & music, Signature moves (the 5 most
distinctive habits). Quote the measured numbers; do not invent fonts or facts not in the data.

DATA:
{data}"""


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=NOWIN, **kw)


def _check_out_dir(out_dir: str) -> Path:
    p = Path(out_dir).expanduser().resolve()
    if p.drive.upper() == "C:":
        raise ValueError("Frames are not stored on drive C. Ask the user for a folder on another drive.")
    p.mkdir(parents=True, exist_ok=True)
    return p


def fetch(source: str, out: Path, progress) -> Path:
    if re.match(r"^https?://", source, re.I):
        progress("downloading the video")
        r = _run(["yt-dlp", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format", "mp4",
                  "-o", str(out / "source.%(ext)s"), "--no-playlist", source])
        files = sorted(out.glob("source.*"), key=lambda f: f.stat().st_size, reverse=True)
        if r.returncode != 0 or not files:
            raise RuntimeError("download failed: " + (r.stderr or r.stdout)[-800:])
        return files[0]
    src = Path(source)
    if not src.exists():
        raise FileNotFoundError(source)
    return src


def probe(src: Path) -> dict:
    r = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(src)])
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    num, den = (int(x) for x in (v.get("avg_frame_rate") or "0/1").split("/"))
    fps = num / den if den else 0
    dur = float(d.get("format", {}).get("duration") or v.get("duration") or 0)
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = abs(int((v.get("tags") or {}).get("rotate", 0) or 0))
    for sd in v.get("side_data_list", []) or []:
        rot = abs(int(sd.get("rotation", rot) or rot))
    if rot in (90, 270):
        w, h = h, w
    g = math.gcd(w, h) or 1
    return {"duration_s": round(dur, 3), "fps": round(fps, 3), "frames": int(v.get("nb_frames") or round(dur * fps)),
            "width": w, "height": h, "aspect": f"{w // g}:{h // g}", "aspect_ratio": round(w / h, 3) if h else None,
            "orientation": "vertical" if h > w else "horizontal" if w > h else "square",
            "video_codec": v.get("codec_name"), "has_audio": a is not None,
            "audio_codec": a.get("codec_name") if a else None}


def cuts(src: Path, meta: dict, progress) -> list[dict]:
    """Every frame's scene-change score. The bar adapts to the video: ordinary motion in a calm
    video scores ~0.02 and a cut ~0.25; in a busy video both run higher."""
    progress("finding cuts (scene changes)")
    vf = f"scale=320:-2,select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file=-"
    for hw in (["-hwaccel", "cuda"], []):
        r = _run(["ffmpeg", "-v", "error", *hw, "-threads", "2", "-i", str(src), "-an", "-vf", vf, "-f", "null", "-"])
        if r.returncode == 0:
            break
    scores, t = [], None
    for line in r.stdout.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"lavfi\.scene_score=([\d.]+)", line)
        if m and t is not None:
            scores.append((t, float(m.group(1))))
    if not scores:
        return []
    p99 = float(np.percentile([s for _, s in scores], 99))
    bar = min(SCENE_MAX, max(SCENE_MIN, 4 * p99))
    out = []
    for t, s in scores:
        if s >= bar and t > 0.2 and (not out or t - out[-1]["time_s"] > 0.25):
            out.append({"time_s": round(t, 3), "frame": int(round(t * meta["fps"])), "score": round(s, 3)})
    return out


def pick_times(meta: dict, cut_list: list[dict]) -> list[float]:
    dur = meta["duration_s"]
    if dur <= SHORT_VIDEO_S:
        return [round(i / MAX_FPS, 3) for i in range(int(dur * MAX_FPS))]
    bounds = [0.0] + [c["time_s"] for c in cut_list] + [dur]
    times = []
    for a, b in zip(bounds, bounds[1:]):
        times.append(a + min(0.15, (b - a) / 2))          # first frame of the shot
        t = a + LONG_SHOT_STEP_S
        while t < b - 0.5:                                 # long shot: more frames inside it
            times.append(t)
            t += LONG_SHOT_STEP_S
    return sorted(round(t, 3) for t in times if t < dur)


def extract(src: Path, meta: dict, times: list[float], frames_dir: Path, progress) -> list[dict]:
    """Grab the chosen moments as JPEGs (max 1280 px), named by source frame number and time."""
    progress(f"exporting {len(times)} frames")
    frames_dir.mkdir(exist_ok=True)
    fps = meta["fps"] or 25
    wanted = sorted({int(round(t * fps)) for t in times})
    expr = "+".join(f"eq(n,{n})" for n in wanted)
    tmp = frames_dir / "_tmp"
    tmp.mkdir(exist_ok=True)
    sel = f"select='{expr}',scale='min(1280,iw)':-2"
    script = frames_dir / "_select.txt"
    script.write_text(sel, encoding="utf-8")
    for hw in (["-hwaccel", "cuda"], []):
        r = _run(["ffmpeg", "-v", "error", "-y", *hw, "-threads", "2", "-i", str(src), "-an",
                  "-filter_script:v", str(script), "-fps_mode", "passthrough", "-q:v", "3",
                  str(tmp / "%06d.jpg")])
        if r.returncode == 0:
            break
    script.unlink(missing_ok=True)
    got = sorted(tmp.glob("*.jpg"))
    rows = []
    for n, f in zip(wanted, got):
        t = n / fps
        name = f"f{n:06d}_t{t:08.3f}.jpg"   # source frame number and time in seconds
        dest = frames_dir / name
        shutil.move(str(f), dest)
        rows.append({"frame": n, "time_s": round(t, 3), "file": str(dest)})
    shutil.rmtree(tmp, ignore_errors=True)
    return rows


def dedupe(rows: list[dict], cut_list: list[dict], progress) -> list[dict]:
    """Delete frames that look the same as the last kept one (never the first frame of a shot)."""
    cut_frames = {c["frame"] for c in cut_list}
    kept, last = [], None
    for r in rows:
        g = np.asarray(Image.open(r["file"]).convert("L").resize((48, 27)), dtype=np.float32)
        new_shot = any(abs(r["frame"] - cf) <= 3 for cf in cut_frames)
        if last is not None and not new_shot and float(np.abs(g - last).mean()) < DUP_DIFF:
            Path(r["file"]).unlink(missing_ok=True)
            continue
        kept.append(r)
        last = g
    progress(f"kept {len(kept)} of {len(rows)} frames after removing near-duplicates")
    return kept


def colours(rows: list[dict]) -> dict:
    """Dominant colours per frame (5) and overall (8), with shares."""
    total: dict[str, float] = {}
    for r in rows:
        im = Image.open(r["file"]).convert("RGB").resize((96, 54))
        q = im.quantize(colors=5, method=Image.Quantize.MEDIANCUT)
        pal = q.getpalette()[:15]
        counts = sorted(q.getcolors(), reverse=True)
        n = sum(c for c, _ in counts)
        r["colours"] = []
        for c, idx in counts:
            hexc = "#%02x%02x%02x" % tuple(pal[idx * 3: idx * 3 + 3])
            r["colours"].append({"hex": hexc, "share": round(c / n, 3)})
            # merge similar colours across frames by rounding to 32 levels
            key = "#%02x%02x%02x" % tuple(min(255, (v // 32) * 32 + 16) for v in pal[idx * 3: idx * 3 + 3])
            total[key] = total.get(key, 0) + c / n
        lum = np.asarray(im.convert("L"), dtype=np.float32)
        r["brightness"] = round(float(lum.mean()) / 255, 3)
        hsv = np.asarray(im.convert("HSV"), dtype=np.float32)
        r["saturation"] = round(float(hsv[..., 1].mean()) / 255, 3)
    s = sum(total.values()) or 1
    top = sorted(total.items(), key=lambda kv: -kv[1])[:8]
    return {"palette": [{"hex": k, "share": round(v / s, 3)} for k, v in top],
            "avg_brightness": round(float(np.mean([r["brightness"] for r in rows])), 3) if rows else None,
            "avg_saturation": round(float(np.mean([r["saturation"] for r in rows])), 3) if rows else None}


def audio(src: Path, meta: dict, progress) -> dict:
    if not meta["has_audio"]:
        return {"has_audio": False}
    progress("measuring audio")
    out: dict = {"has_audio": True}
    r = _run(["ffmpeg", "-v", "info", "-nostats", "-threads", "2", "-i", str(src), "-vn",
              "-af", "ebur128=framelog=quiet,silencedetect=noise=-40dB:d=0.6", "-f", "null", "-"])
    m = re.search(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    out["loudness_lufs"] = float(m.group(1)) if m else None
    m = re.search(r"LRA:\s+([\d.]+) LU", r.stderr)
    out["loudness_range_lu"] = float(m.group(1)) if m else None
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    sil = [(a, b) for a, b in zip(starts, ends + [meta["duration_s"]] * (len(starts) - len(ends)))]
    out["silences"] = [{"from_s": round(a, 2), "to_s": round(b, 2)} for a, b in sil]
    quiet = sum(b - a for a, b in sil)
    out["sound_coverage_pct"] = round(100 * (1 - quiet / meta["duration_s"]), 1) if meta["duration_s"] else None
    # tempo: autocorrelation of an onset-strength envelope (works for music with a beat)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-threads", "2", "-i", str(src), "-vn", "-ac", "1", "-ar", "11025",
                          "-f", "f32le", "-"], capture_output=True, creationflags=NOWIN).stdout
    x = np.frombuffer(raw, np.float32)
    hop = 256
    if len(x) > hop * 400:
        frames = x[: len(x) // hop * hop].reshape(-1, hop)
        env = np.log1p(np.sqrt((frames ** 2).mean(axis=1)) * 1000)
        onset = np.maximum(np.diff(env), 0)
        onset -= onset.mean()
        ac = np.correlate(onset, onset, "full")[len(onset) - 1:]
        fps = 11025 / hop
        lo, hi = int(fps * 60 / 180), int(fps * 60 / 70)       # 70-180 BPM
        lag = lo + int(np.argmax(ac[lo:hi]))
        strength = float(ac[lag] / ac[0]) if ac[0] > 0 else 0
        out["tempo_bpm_estimate"] = round(60 * fps / lag, 1)
        out["beat_strength"] = round(strength, 3)            # ~>0.15: steady beat (music), low: speech/none
    out["music_identification"] = "not available offline"
    return out


def look(rows: list[dict], progress) -> None:
    """Qwen 3.5 (local, vision) describes each kept frame. One model load for all frames."""
    sample = rows
    if len(rows) > MAX_VISION_FRAMES:
        step = len(rows) / MAX_VISION_FRAMES
        sample = [rows[int(i * step)] for i in range(MAX_VISION_FRAMES)]
    for i, r in enumerate(sample, 1):
        if i == 1 or i % 10 == 0:
            progress(f"local vision model: frame {i} of {len(sample)}")
        try:
            txt = llm.chat("local", FRAME_PROMPT, images=[r["file"]], json_mode=True, num_ctx=8192)
            r["look"] = json.loads(txt)
        except Exception as exc:  # noqa: BLE001
            r["look"] = {"error": f"{exc.__class__.__name__}: {str(exc)[:200]}"}


def _summary(meta: dict, cut_list: list[dict], rows: list[dict], col: dict, aud: dict) -> dict:
    dur = meta["duration_s"]
    bounds = [0.0] + [c["time_s"] for c in cut_list] + [dur]
    shots = [b - a for a, b in zip(bounds, bounds[1:]) if b > a]
    looks = [r["look"] for r in rows if isinstance(r.get("look"), dict) and "error" not in r["look"]]

    def avg(key):
        vals = [float(l.get(key)) for l in looks if isinstance(l.get(key), (int, float))]
        return round(float(np.mean(vals)), 1) if vals else None

    shot_types: dict[str, int] = {}
    for l in looks:
        shot_types[str(l.get("shot", "other"))] = shot_types.get(str(l.get("shot", "other")), 0) + 1
    with_text = sum(1 for l in looks if str(l.get("text_on_screen", "none")).strip().lower() not in ("", "none"))
    return {
        "cuts": len(cut_list), "shots": len(shots),
        "avg_shot_s": round(float(np.mean(shots)), 2) if shots else None,
        "median_shot_s": round(float(np.median(shots)), 2) if shots else None,
        "shortest_shot_s": round(min(shots), 2) if shots else None,
        "longest_shot_s": round(max(shots), 2) if shots else None,
        "cuts_per_minute": round(len(cut_list) / dur * 60, 1) if dur else None,
        "frames_studied": len(looks), "shot_types": shot_types,
        "people_screen_pct_avg": avg("people_screen_pct"), "graphics_screen_pct_avg": avg("graphics_screen_pct"),
        "frames_with_text_pct": round(100 * with_text / len(looks), 1) if looks else None,
        "colour": col, "audio": {k: v for k, v in aud.items() if k != "silences"},
    }


def study_video(source: str, out_dir: str, progress=lambda m: None) -> dict:
    t0 = time.time()
    out = _check_out_dir(out_dir)
    src = fetch(source, out, progress)
    meta = probe(src)
    if not meta["fps"] or not meta["duration_s"]:
        raise RuntimeError("could not read the video's frame rate or length")
    cut_list = cuts(src, meta, progress)
    rows = extract(src, meta, pick_times(meta, cut_list), out / "frames", progress)
    rows = dedupe(rows, cut_list, progress)
    col = colours(rows)
    aud = audio(src, meta, progress)
    look(rows, progress)
    summary = _summary(meta, cut_list, rows, col, aud)

    progress("writing the style guide")
    notes = [{"t": r["time_s"], **{k: v for k, v in r.get("look", {}).items()
                                    if k in ("shot", "graphics", "text_on_screen", "text_style", "borders_outlines",
                                             "layout", "lighting_colour_mood", "notable")}}
             for r in rows if isinstance(r.get("look"), dict) and "error" not in r["look"]]
    data = json.dumps({"video": meta, "measured": summary, "frame_notes": notes[:120]}, ensure_ascii=False)
    try:
        guide = llm.chat("local", GUIDE_PROMPT.format(data=data), num_ctx=32768, think=False)
    except Exception as exc:  # noqa: BLE001
        guide = f"(style guide not written: {exc})"

    result = {"source": source, "file": str(src), "video": meta, "measured": summary, "cuts": cut_list,
              "frames": [{k: v for k, v in r.items()} for r in rows], "audio_detail": aud,
              "seconds": round(time.time() - t0, 1)}
    (out / "study.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    m = meta
    md = [f"# Style study: {Path(str(src)).name}", "",
          f"Source: {source}", "",
          "## Measured", "",
          f"- {m['width']}x{m['height']} ({m['aspect']}, {m['orientation']}), {m['fps']} fps, "
          f"{m['duration_s']} s, {m['frames']} frames",
          f"- Cuts: {summary['cuts']} ({summary['cuts_per_minute']}/min); shot length avg {summary['avg_shot_s']} s, "
          f"median {summary['median_shot_s']} s, range {summary['shortest_shot_s']}-{summary['longest_shot_s']} s",
          f"- Screen share (avg): people {summary['people_screen_pct_avg']}%, graphics {summary['graphics_screen_pct_avg']}%; "
          f"text on screen in {summary['frames_with_text_pct']}% of frames",
          f"- Shot types: {summary['shot_types']}",
          f"- Palette: " + ", ".join(f"{c['hex']} {round(c['share'] * 100)}%" for c in col["palette"]),
          f"- Brightness {col['avg_brightness']}, saturation {col['avg_saturation']} (0-1)",
          f"- Audio: {aud.get('loudness_lufs')} LUFS, sound in {aud.get('sound_coverage_pct')}% of the video, "
          f"tempo ~{aud.get('tempo_bpm_estimate')} BPM (beat strength {aud.get('beat_strength')})",
          f"- Frames kept: {len(rows)} in `frames/` (named by source frame number and time)", "",
          "## Style guide (local Qwen 3.5)", "", guide.strip(), ""]
    (out / "study.md").write_text("\n".join(md), encoding="utf-8")
    return {"out_dir": str(out), "study_md": str(out / "study.md"), "study_json": str(out / "study.json"),
            "frames_kept": len(rows), "cuts": len(cut_list), "duration_s": meta["duration_s"],
            "seconds": result["seconds"]}
