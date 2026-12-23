"""Text work on SRT files. Timings never change: only each cue's text is rewritten, so the
result drops straight onto the same timeline.

  translate_srt : hi-en (Hinglish or Hindi -> English) or en-hi (English -> Hinglish).
                  Gemini first (best at language, uses no local GPU/RAM), local Qwen 3.5 if
                  Gemini fails. Configured in models.yaml `translation`.
  edit_srt      : grunt work on a transcript (capitalise, mark nouns, trim fillers...) by the
                  local model only. Configured in models.yaml `srt_edit`.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

import llm
import srtio

CFG = yaml.safe_load((Path(__file__).parent / "models.yaml").read_text(encoding="utf-8"))

DIRECTIONS = {
    "hi-en": ("English", "Translate each item from Hindi (written in English letters, 'Hinglish', or in "
                         "Devanagari) into natural, spoken-style English subtitles. Keep English words "
                         "the speaker already used. Keep names, brands and numbers.", ".en.srt"),
    "en-hi": ("Hinglish", "Translate each item from English into natural spoken Hindi, written ONLY in "
                          "English letters (Hinglish, e.g. 'mujhe video bhej do, theek hai?'). Never use "
                          "Devanagari. Keep common English words Indians use as they are (video, edit, "
                          "shot, content, brand). Keep names, brands and numbers.", ".hinglish.srt"),
}

BATCH_PROMPT = """{task}
The items are consecutive subtitle lines of one video, in order. Use the neighbouring lines for
context, but each output item must hold only the meaning of the same input item: never move
words between items, never merge or split items. Exactly {n} items in, {n} items out.
Input (JSON array): {items}
Reply with only a JSON array of {n} strings."""


def _run_batches(texts: list[str], task: str, workers: list[str], batch: dict,
                 check=lambda s: True, progress=lambda m: None, think: bool = False) -> tuple[list[str], list[str]]:
    """Process texts in batches through the first worker that returns a valid list."""
    out: list[str] = []
    used: list[str] = []
    dead: set[str] = set()

    def attempt(items: list[str], name: str) -> list[str] | None:
        prompt = BATCH_PROMPT.format(task=task, n=len(items), items=json.dumps(items, ensure_ascii=False))
        for _ in range(2):
            res = llm.json_list(llm.chat(name, prompt, think=think), len(items))
            if res and all(check(x) for x in res):
                return res
        if len(items) > 6:  # halve the batch and try again
            mid = len(items) // 2
            a, b = attempt(items[:mid], name), None
            if a is not None:
                b = attempt(items[mid:], name)
            return a + b if a is not None and b is not None else None
        return None

    i = 0
    while i < len(texts):
        res = None
        for name in workers:
            if name in dead:
                continue
            size = int(batch.get(name, batch.get("default", 40)))
            chunk = texts[i:i + size]
            try:
                progress(f"{name}: lines {i + 1}-{i + len(chunk)} of {len(texts)}")
                res = attempt(chunk, name)
            except Exception as exc:  # noqa: BLE001
                progress(f"{name} unavailable ({exc.__class__.__name__}: {str(exc)[:120]}), trying next")
                dead.add(name)
                continue
            if res:
                if name not in used:
                    used.append(name)
                break
        if not res:
            raise RuntimeError(f"no worker produced a valid result for lines {i + 1}+ (tried {workers})")
        out += res
        i += len(res)
    return out, used


def translate_srt(path: str, direction: str, out: str | None = None, progress=lambda m: None) -> dict:
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {list(DIRECTIONS)}")
    lang, task, suffix = DIRECTIONS[direction]
    cues = srtio.read(path)
    cfg = CFG.get("translation", {})
    import hinglish
    check = (lambda s: not hinglish.DEVA.search(s)) if direction == "en-hi" else (lambda s: True)
    texts, used = _run_batches([c["text"].replace("\n", " ") for c in cues], task,
                               cfg.get("workers", ["gemini", "local"]), cfg.get("batch_cues", {}), check, progress)
    dest = out or str(Path(path).with_suffix("")) + suffix
    srtio.write(dest, [{**c, "text": t} for c, t in zip(cues, texts)])
    return {"source": path, "srt": dest, "direction": direction, "language": lang,
            "cues": len(cues), "models": used}


def edit_srt(path: str, instruction: str, out: str | None = None, progress=lambda m: None) -> dict:
    cues = srtio.read(path)
    cfg = CFG.get("srt_edit", {})
    task = ("Apply this edit to each subtitle item and return the edited text of every item "
            "(unchanged if the edit does not apply to it). Simple subtitle tags such as <b>, <i>, "
            f"<u> and <font color=\"#RRGGBB\"> are allowed.\nEdit: {instruction}")
    texts, used = _run_batches([c["text"].replace("\n", " ") for c in cues], task,
                               cfg.get("workers", ["local"]), cfg.get("batch_cues", {}), progress=progress,
                               think=bool(cfg.get("think", True)))
    dest = out or str(Path(path).with_suffix("")) + ".edited.srt"
    srtio.write(dest, [{**c, "text": t} for c, t in zip(cues, texts)])
    changed = sum(1 for c, t in zip(cues, texts) if c["text"].replace("\n", " ") != t)
    return {"source": path, "srt": dest, "instruction": instruction, "cues": len(cues),
            "changed": changed, "models": used}
