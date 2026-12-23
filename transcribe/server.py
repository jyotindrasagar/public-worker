"""MCP server 'transcribe': local speech-to-text for the worker module.

quick     -> Parakeet text, paragraphs at pauses (meetings, notes, documents). Returns at once.
accurate  -> best text model + cross-check + WhisperX word timing (editing, subtitles).
             Runs as a background job; poll transcribe_job. Writes .words.json/.srt/.vtt/.txt
             next to each media file.
translate_srt / edit_srt -> text work on an SRT, timings kept (background job).
study_video -> frames, cuts, colours, audio and a style guide of a reference video (background job).
Models load on demand and unload when idle (config/resources.yaml); one local GPU job at a
time across the whole module. Every job here runs one at a time, in order.
"""

from __future__ import annotations

import itertools
import queue
import threading
import time
import traceback

from mcp.server.mcpserver import MCPServer

import engine
from worker_module import resources

mcp = MCPServer("transcribe")
_jobs: dict[str, dict] = {}
_queue: queue.Queue = queue.Queue()
_ids = itertools.count(1)


def _worker() -> None:
    while True:
        jid = _queue.get()
        job = _jobs[jid]
        job["state"], job["started"] = "running", time.time()
        try:
            job["results"] = job.pop("_run")(lambda m: job.update(progress=m))
            job["state"] = "done"
        except Exception as exc:  # noqa: BLE001
            job["state"], job["error"] = "failed", f"{exc}\n{traceback.format_exc()[-1500:]}"
        job["finished"] = time.time()


threading.Thread(target=_worker, daemon=True).start()


@mcp.tool()
def transcribe_quick(paths: list[str], language: str = "en") -> list[dict]:
    """Fast transcript (local GPU) for notes, meetings, documents. Text only, no timing.
    Writes <file>.transcript.txt.
    paths: absolute paths to audio or video files.
    language: 'en' (Parakeet, paragraphs at pauses) or 'hi' (Hindi speech written as Hinglish,
    i.e. Hindi in English letters; never Devanagari)."""
    return engine.quick(paths, language)


@mcp.tool()
def transcribe_accurate(paths: list[str], text_model: str | None = None, cross_check: bool = True,
                        language: str = "en") -> dict:
    """Edit-grade English transcript with word-by-word timing, for video editing and subtitles.
    Text from the best local model, a second model cross-checks it (disagreements are listed
    for review), WhisperX aligns every word. Writes <file>.words.json, .srt, .vtt and
    .transcript.txt. Runs in the background: returns a job id for transcribe_job.
    text_model: override the configured text model ('cohere', 'qwen3' or 'parakeet').
    language: 'en' (Cohere + Parakeet cross-check) or 'hi' (Hindi: Qwen3-ASR checked piece by
    piece against Whisper large-v3, WhisperX Hindi word timing, words written as Hinglish)."""
    engine.lang_cfg(language)  # reject unknown languages before queueing
    return _enqueue("transcribe_accurate", {"paths": paths, "language": language},
                    lambda pr: engine.accurate(paths, text_model, cross_check, progress=pr, language=language))


def _enqueue(kind: str, info: dict, run) -> dict:
    jid = f"J{next(_ids)}"
    _jobs[jid] = {"id": jid, "kind": kind, **info, "_run": run,
                  "state": "queued", "queued": time.time(), "progress": "waiting for the jobs ahead"}
    _queue.put(jid)
    return {"job": jid, "queued_ahead": _queue.qsize() - 1}


@mcp.tool()
def translate_srt(path: str, direction: str) -> dict:
    """Translate a subtitle file line by line; every line keeps its exact start and end time.
    direction: 'hi-en' (Hinglish/Hindi -> English, writes <name>.en.srt) or 'en-hi'
    (English -> Hinglish, writes <name>.hinglish.srt). Gemini translates (no local GPU/RAM);
    local Qwen 3.5 takes over if Gemini is unavailable. Background job: poll transcribe_job."""
    import textjobs
    if direction not in textjobs.DIRECTIONS:
        raise ValueError(f"direction must be one of {list(textjobs.DIRECTIONS)}")
    return _enqueue("translate_srt", {"path": path, "direction": direction},
                    lambda pr: textjobs.translate_srt(path, direction, progress=pr))


@mcp.tool()
def edit_srt(path: str, instruction: str) -> dict:
    """Grunt work on a transcript by the LOCAL model (Qwen 3.5), timings untouched: e.g.
    'capitalise the first word of every line', 'wrap nouns in <b></b>', 'remove filler words',
    'colour brand names <font color="#FFD400">'. Writes <name>.edited.srt. Background job."""
    import textjobs
    return _enqueue("edit_srt", {"path": path, "instruction": instruction},
                    lambda pr: textjobs.edit_srt(path, instruction, progress=pr))


@mcp.tool()
def study_video(source: str, out_dir: str) -> dict:
    """Study a reference video's style (for learning a look, not for the edit itself).
    ALWAYS ask the user where to store it first; out_dir must be a folder they name, never on
    drive C (refused). source: a local video path or a link (downloaded with yt-dlp).
    Measures resolution, aspect, fps and frame count; finds every cut (frame number + time) and
    shot lengths; exports frames (5/s for videos up to 40 s, else one per shot plus every 2 s of
    long shots), deletes near-duplicates and names each kept frame by its source frame number
    and time; measures colours and audio (loudness, silences, tempo); local Qwen 3.5 vision
    describes every frame (shot type, people vs graphics share, text and font look, borders,
    layout). Writes study.md (style guide) and study.json in out_dir. Background job."""
    import study
    study._check_out_dir(out_dir)  # refuse drive C before queueing
    return _enqueue("study_video", {"source": source, "out_dir": out_dir},
                    lambda pr: study.study_video(source, out_dir, progress=pr))


@mcp.tool()
def transcribe_job(job: str) -> dict:
    """Status, progress and results of a background job (transcription, translation, edit, study)."""
    j = {k: v for k, v in (_jobs.get(job) or {"error": f"no job {job}"}).items() if not k.startswith("_")}
    if j.get("started"):
        j["elapsed_s"] = round((j.get("finished") or time.time()) - j["started"], 1)
    return j


@mcp.tool()
def local_resources() -> dict:
    """GPU memory, the local GPU job running now, and which local models are loaded
    (module transcription models and Ollama)."""
    return engine.status()


@mcp.tool()
def unload_local_models() -> dict:
    """Free GPU memory now: unload this server's speech models and every Ollama model."""
    return {"transcribe": engine.POOL.unload(), "ollama": resources.ollama_unload_all(),
            "vram": resources.vram()}


if __name__ == "__main__":
    mcp.run("stdio")
