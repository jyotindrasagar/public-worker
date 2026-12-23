"""Local transcription engine (runs in transcribe/.venv).

Tiers (transcribe/models.yaml):
  quick     Parakeet, text only, paragraphs at pauses. Seconds per hour of audio.
  accurate  best text model + cross-check model + WhisperX word timing (align.py,
            a separate process so PyTorch frees all its memory when it exits).

Every model goes through worker_module.resources: one local GPU job at a time across the
module, VRAM made before loading, idle models unloaded. Batches run stage by stage
(all files through model A, unload, then model B...) so each model loads once.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("TRANSCRIBE_NATIVE_PROVIDER", "cu12")

from worker_module import resources  # noqa: E402

CFG = yaml.safe_load((HERE / "models.yaml").read_text(encoding="utf-8"))
SR = 16000
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ── audio ───────────────────────────────────────────────────────────────────

def load_audio(path: str | Path, start_s: float | None = None, dur_s: float | None = None) -> np.ndarray:
    """Any audio/video file -> mono 16 kHz float32, via ffmpeg (CPU)."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "2"]
    if start_s:
        cmd += ["-ss", str(start_s)]
    cmd += ["-i", str(path)]
    if dur_s:
        cmd += ["-t", str(dur_s)]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    out = subprocess.run(cmd, capture_output=True, check=True, creationflags=NOWIN).stdout
    return np.frombuffer(out, np.float32).copy()


def chunks(pcm: np.ndarray, max_s: float) -> list[tuple[int, int]]:
    """Cut long audio into <= max_s pieces at the quietest 30 ms frame of each window's tail."""
    n, step, max_n = len(pcm), int(0.03 * SR), int(max_s * SR)
    out, start = [], 0
    while n - start > max_n:
        lo, hi = start + int(max_n * 0.6), start + max_n
        frames = pcm[lo:hi][: (hi - lo) // step * step].reshape(-1, step)
        cut = lo + int(np.argmin((frames ** 2).mean(axis=1))) * step + step // 2
        out.append((start, cut))
        start = cut
    out.append((start, n))
    return out


# ── model pool: lazy load, idle unload, cooperative eviction ────────────────

class Pool:
    def __init__(self) -> None:
        self.models: dict[str, tuple[object, float]] = {}
        self.lock = threading.RLock()
        self.started = time.time()
        threading.Thread(target=self._janitor, daemon=True).start()

    def path(self, name: str) -> str:
        from huggingface_hub import hf_hub_download
        m = CFG["models"][name]
        try:  # already on disk: no network round-trip
            return hf_hub_download(m["repo"], m["file"], local_files_only=True)
        except Exception:
            return hf_hub_download(m["repo"], m["file"])

    def get(self, name: str):
        import transcribe_cpp
        with self.lock:
            if name in self.models:
                model, _ = self.models[name]
            else:
                for other in [n for n in self.models if n != name]:  # switch: drop our idle models
                    self.unload(other)
                resources.make_room(CFG["models"][name]["vram_mb"], keep=f"transcribe:{name}")
                model = transcribe_cpp.Model(self.path(name))
                resources.record_resident(f"transcribe:{name}", CFG["models"][name]["vram_mb"], True)
            self.models[name] = (model, time.time())
            return model

    def touch(self, name: str) -> None:
        with self.lock:
            if name in self.models:
                self.models[name] = (self.models[name][0], time.time())

    def unload(self, name: str | None = None) -> list[str]:
        with self.lock:
            names = [name] if name else list(self.models)
            for n in names:
                if n in self.models:
                    self.models.pop(n)[0].close()
                    resources.record_resident(f"transcribe:{n}", 0, False)
            return names

    def loaded(self) -> dict:
        with self.lock:
            return {n: round(time.time() - t) for n, (_, t) in self.models.items()}

    def _janitor(self) -> None:
        idle = resources.settings()["idle_unload_s"]
        last_check = time.time()
        while True:
            time.sleep(5)
            evict = resources.eviction_requested(last_check)
            last_check = time.time()
            with self.lock:
                for n, (_, t) in list(self.models.items()):
                    if evict or time.time() - t > idle:
                        self.unload(n)


POOL = Pool()


LANGS = ("en", "hi")


def lang_cfg(language: str) -> dict:
    if language not in LANGS:
        raise ValueError(f"language must be one of {LANGS} (got {language!r})")
    return CFG.get("languages", {}).get(language, {})


def _split(pcm: np.ndarray, a: int, b: int) -> int:
    """Quietest 30 ms point in the middle half of [a, b): where to split a piece in two."""
    step = int(0.03 * SR)
    lo, hi = a + (b - a) // 4, a + 3 * (b - a) // 4
    frames = pcm[lo:hi][: (hi - lo) // step * step].reshape(-1, step)
    return lo + int(np.argmin((frames ** 2).mean(axis=1))) * step + step // 2


def _run(name: str, pcm: np.ndarray, timestamps: str = "none", language: str = "en",
         bounds: list[tuple[int, int]] | None = None) -> list[dict]:
    """Transcribe pcm with model `name` piece by piece; returns segments (seconds) with words.
    bounds: sample ranges to use (so a cross-check model sees exactly the same pieces).
    A piece that hits the model's output cap is split at its quietest point and retried."""
    import transcribe_cpp
    model = POOL.get(name)
    chunk_s = lang_cfg(language).get("chunk_max_s", CFG["chunk_max_s"])
    if language != "en":
        timestamps = "none"  # word times come from WhisperX for non-English
    todo = list(bounds) if bounds else chunks(pcm, chunk_s)
    segs = []
    with model.session() as s:
        while todo:
            a, b = todo.pop(0)
            try:
                r = s.run(pcm[a:b], language=language, timestamps=timestamps)
            except transcribe_cpp.OutputTruncated:
                if b - a < 2 * SR:
                    raise
                mid = _split(pcm, a, b)
                todo[:0] = [(a, mid), (mid, b)]
                continue
            off = a / SR
            words = [{"w": w.text, "s": off + w.t0_ms / 1000, "e": off + w.t1_ms / 1000} for w in r.words]
            segs.append({"start": off, "end": b / SR, "text": r.text.strip(), "words": words})
            POOL.touch(name)
    return segs


# ── Hinglish (Hindi output is always Hindi in English letters, never Devanagari) ──

def _hinglish_pieces(segs: list[dict]) -> list[dict]:
    """Quick tier, Hindi: each piece converted to Hinglish; words spread over the piece's time."""
    import hinglish, srtio
    segs = [s for s in segs if s["text"]]
    conv, _ = hinglish.convert_pieces([{"words": s["text"].split(), "hint": ""} for s in segs])
    return [w for s, words in zip(segs, conv) for w in srtio.spread(" ".join(words), s["start"], s["end"])]


def _hinglish_words(words: list[dict], segs: list[dict], segs2: list[dict] | None,
                    progress=lambda m: None) -> tuple[list[dict], str]:
    """Replace aligned Devanagari words with Hinglish, one for one (timings unchanged)."""
    import hinglish
    counts = [len(s["text"].split()) for s in segs if s["text"]]
    hints = [b["text"] for a, b in zip(segs, segs2)] if segs2 else [""] * len(segs)
    hints = [h for s, h in zip(segs, hints) if s["text"]]
    if sum(counts) != len(words):  # aligner split differently: treat as one piece
        counts, hints = [len(words)], [" ".join(hints)]
    pieces, k = [], 0
    for c, h in zip(counts, hints):
        pieces.append({"words": [w["w"] for w in words[k:k + c]], "hint": h}); k += c
    conv, method = hinglish.convert_pieces(pieces, progress)
    flat = [x for p in conv for x in p]
    return [{**w, "w": x} for w, x in zip(words, flat)], method


# ── quick tier ──────────────────────────────────────────────────────────────

def quick(paths: list[str], language: str = "en") -> list[dict]:
    """Text only, paragraphs at pauses. Parakeet's own coarse word times are used only to find pauses.
    language: 'en' (Parakeet) or 'hi' (Qwen3-ASR, written out as Hinglish)."""
    name = lang_cfg(language).get("quick_text") or CFG["tiers"]["quick"]["text"]
    out = []
    staged = []
    with resources.gpu_job(f"transcribe:{name}", CFG["models"][name]["vram_mb"]):
        for p in paths:  # stage 1: speech model over every file
            t0 = time.time()
            pcm = load_audio(p)
            staged.append((p, t0, len(pcm), _run(name, pcm, timestamps="word", language=language)))
        if language == "hi":
            POOL.unload(name)  # stage 2 (Hinglish) may load a local language model
    for p, t0, n_samples, segs in staged:  # stage 2: text work
        import srtio
        words = _hinglish_pieces(segs) if language == "hi" else [w for s in segs for w in s["words"]]
        if not words:  # model without word times: spread each piece's text over the piece
            words = [w for s in segs for w in srtio.spread(s["text"], s["start"], s["end"])]
        paras, cur, prev_end, para_start = [], [], None, None
        for w in words:
            if cur and ((w["s"] - prev_end > CFG["paragraph_pause_s"])
                        or (language == "hi" and w["s"] - para_start > 30 and cur[-1][-1:] in ".?!")):
                paras.append(" ".join(cur))
                cur = []
            if not cur:
                para_start = w["s"]
            cur.append(w["w"])
            prev_end = w["e"]
        if cur:
            paras.append(" ".join(cur))
        text = "\n\n".join(paras)
        dest = Path(p).with_suffix(".transcript.txt")
        dest.write_text(text + "\n", encoding="utf-8")
        srt = srtio.write(Path(p).with_suffix(".srt"), srtio.from_words(words))
        out.append({"file": str(p), "model": name, "language": language, "audio_s": round(n_samples / SR, 1),
                    "seconds": round(time.time() - t0, 1), "txt": str(dest), "srt": srt, "text": text})
    return out


# ── accurate tier ───────────────────────────────────────────────────────────

def _norm(w: str) -> str:
    import unicodedata
    w = unicodedata.normalize("NFKC", w).lower().replace("\u2019", "'")
    return re.sub(r"[^a-z0-9']", "", w)


def disagreements(a: str, b: str, ctx: int = 4) -> list[dict]:
    """Where two transcripts differ (ignoring case/punctuation): the review list."""
    wa, wb = a.split(), b.split()
    na, nb = [_norm(x) for x in wa], [_norm(x) for x in wb]
    diffs = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=na, b=nb, autojunk=False).get_opcodes():
        if op != "equal":
            diffs.append({"primary": " ".join(wa[i1:i2]), "second": " ".join(wb[j1:j2]),
                          "context": " ".join(wa[max(0, i1 - ctx):i2 + ctx]), "word_index": i1})
    return diffs


def _norm_chars(s: str) -> str:
    """Letters and vowel signs only (any script): drops punctuation, symbols and spaces."""
    import unicodedata
    s = unicodedata.normalize("NFKC", s).lower()
    return "".join(c for c in s if unicodedata.category(c)[0] in "LMN")


def _is_latin(word: str) -> bool:
    return any("a" <= c <= "z" for c in word)


def _word_diff(a: str, b: str) -> tuple[float, list[tuple[str, str]]]:
    """Word-level agreement that ignores script: an English word written in Latin by one
    model and in Devanagari by the other ("recorded" vs "रिकॉर्डेड") counts as agreeing.
    Returns (similarity 0-1, the word pairs that really differ)."""
    wa = [w for w in (_norm_chars(x) for x in a.split()) if w]
    wb = [w for w in (_norm_chars(x) for x in b.split()) if w]
    if not wa and not wb:
        return 1.0, []
    same, diffs = 0, []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=wa, b=wb, autojunk=False).get_opcodes():
        if op == "equal":
            same += i2 - i1
            continue
        xs, ys = wa[i1:i2], wb[j1:j2]
        for k in range(max(len(xs), len(ys))):
            x, y = (xs[k] if k < len(xs) else ""), (ys[k] if k < len(ys) else "")
            if x and y and (_is_latin(x) != _is_latin(y)
                            or difflib.SequenceMatcher(a=x, b=y).ratio() >= 0.75):
                same += 1  # script swap or spelling variant of the same word
            else:
                diffs.append((x, y))
    return 2 * same / (len(wa) + len(wb)), diffs


def piece_similarity(a: str, b: str) -> float:
    return _word_diff(a, b)[0]


def chunk_review(segs: list[dict], segs2: list[dict], threshold: float) -> list[dict]:
    """Compare two models piece by piece (same boundaries). Pieces whose wording agrees less
    than `threshold` are flagged with both versions and the differing words; the primary
    text is kept."""
    out = []
    for a, b in zip(segs, segs2):
        sim, diffs = _word_diff(a["text"], b["text"])
        if sim < threshold:
            out.append({"start": round(a["start"], 2), "end": round(a["end"], 2), "similarity": round(sim, 2),
                        "differs": [f"{x or '-'} / {y or '-'}" for x, y in diffs],
                        "primary": a["text"], "second": b["text"]})
    return out


def _align(audio: str, segments: list[dict], language: str = "en") -> list[dict]:
    """WhisperX forced alignment in its own process (PyTorch), word times in seconds."""
    py = HERE / ".venv-align" / "Scripts" / "python.exe"
    req = HERE / ".align-req.json"
    req.write_text(json.dumps({"audio": str(audio), "segments": segments, "language": language},
                              ensure_ascii=False), encoding="utf-8")
    try:
        r = subprocess.run([str(py), str(HERE / "align.py"), str(req)], capture_output=True,
                           text=True, encoding="utf-8", timeout=3600, creationflags=NOWIN)
    finally:
        req.unlink(missing_ok=True)
    if r.returncode != 0:
        raise RuntimeError("alignment failed: " + r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def _srt_time(t: float, sep: str = ",") -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)):03d}"


def _cues(words: list[dict], max_chars: int = 42, max_s: float = 6.0, gap_s: float = 0.8) -> list[dict]:
    cues, cur = [], []
    for w in words:
        if cur and (len(" ".join(x["w"] for x in cur + [w])) > max_chars or w["e"] - cur[0]["s"] > max_s
                    or w["s"] - cur[-1]["e"] > gap_s or cur[-1]["w"][-1:] in ".?!"):
            cues.append(cur)
            cur = []
        cur.append(w)
    if cur:
        cues.append(cur)
    return [{"start": c[0]["s"], "end": c[-1]["e"], "text": " ".join(x["w"] for x in c)} for c in cues]


def write_outputs(path: str, words: list[dict], text: str, meta: dict) -> dict:
    base = Path(path)
    cues = _cues(words)
    files = {
        "json": base.with_suffix(".words.json"),
        "srt": base.with_suffix(".srt"),
        "vtt": base.with_suffix(".vtt"),
        "txt": base.with_suffix(".transcript.txt"),
    }
    files["json"].write_text(json.dumps({**meta, "text": text, "words": words}, indent=1, ensure_ascii=False), encoding="utf-8")
    files["srt"].write_text("\n".join(f"{i}\n{_srt_time(c['start'])} --> {_srt_time(c['end'])}\n{c['text']}\n"
                                      for i, c in enumerate(cues, 1)), encoding="utf-8")
    files["vtt"].write_text("WEBVTT\n\n" + "\n".join(
        f"{_srt_time(c['start'], '.')} --> {_srt_time(c['end'], '.')}\n{c['text']}\n" for c in cues), encoding="utf-8")
    files["txt"].write_text(text + "\n", encoding="utf-8")
    return {k: str(v) for k, v in files.items()}


def accurate(paths: list[str], text_model: str | None = None, cross_check: bool = True,
             progress=lambda msg: None, language: str = "en") -> list[dict]:
    tier, lc = CFG["tiers"]["accurate"], lang_cfg(language)
    primary = text_model or lc.get("accurate_text") or tier["text"]
    second = (lc["cross_check"] if "cross_check" in lc else tier.get("cross_check")) if cross_check else None
    jobs = [{"file": p, "t0": time.time()} for p in paths]

    # Stage 1: decode all audio (CPU)
    for j in jobs:
        progress(f"decoding {Path(j['file']).name}")
        j["pcm"] = load_audio(j["file"])

    # Stage 2: primary text for every file, then unload
    with resources.gpu_job(f"transcribe:{primary}", CFG["models"][primary]["vram_mb"]):
        for j in jobs:
            progress(f"{primary}: {Path(j['file']).name}")
            j["segs"] = _run(primary, j["pcm"], language=language)
        POOL.unload(primary)

    # Stage 3: second opinion for every file, then unload
    if second and second != primary:
        with resources.gpu_job(f"transcribe:{second}", CFG["models"][second]["vram_mb"]):
            for j in jobs:
                progress(f"{second}: {Path(j['file']).name}")
                bounds = [(int(s["start"] * SR), int(s["end"] * SR)) for s in j["segs"]]
                j["segs2"] = _run(second, j["pcm"], language=language, bounds=bounds)
            POOL.unload(second)

    # Stage 4: WhisperX word timing (separate process; GPU lease held while it runs)
    results = []
    for j in jobs:
        text = " ".join(s["text"] for s in j["segs"] if s["text"])
        progress(f"aligning {Path(j['file']).name}")
        segs = [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in j["segs"] if s["text"]]
        with resources.gpu_job("transcribe:whisperx-align", 1500):
            words = _align(j["file"], segs, language)
        if "segs2" not in j:
            review = []
        elif language == "en":
            review = disagreements(text, " ".join(s["text"] for s in j["segs2"]))
        else:
            review = chunk_review(j["segs"], j["segs2"], lc.get("agree_threshold", 0.75))
        script = None
        if language == "hi":
            progress(f"hinglish: {Path(j['file']).name}")
            words, script = _hinglish_words(words, j["segs"], j.get("segs2"), progress)
            text = " ".join(w["w"] for w in words)
            import hinglish
            for rv in review:  # review list in Hinglish too: never Devanagari in output
                rv.pop("primary", None); rv.pop("second", None)
                rv["text"] = " ".join(w["w"] for w in words if rv["start"] - 0.05 <= w["s"] < rv["end"])
                rv["differs"] = [" / ".join(hinglish.rule_based(x) for x in d.split(" / ")) for d in rv["differs"]]
        meta = {"file": j["file"], "language": language, "script": script or "latin", "text_model": primary, "cross_check_model": second, "aligner": "whisperx",
                "audio_s": round(len(j["pcm"]) / SR, 1), "review": review}
        files = write_outputs(j["file"], words, text, meta)
        results.append({**{k: v for k, v in meta.items() if k != "review"}, "files": files,
                        "review_count": len(review), "review": review[:30],
                        "seconds": round(time.time() - j["t0"], 1)})
    return results


def status() -> dict:
    return {"loaded": POOL.loaded(), "resources": resources.status()}
