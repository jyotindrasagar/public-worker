"""Read and write SRT subtitle files. Every transcript the module makes is also an SRT, so
any editor (Premiere, Resolve, Blender...) can import it in one step."""

from __future__ import annotations

import re
from pathlib import Path

_TS = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")


def _sec(ts: str) -> float:
    h, m, s, ms = (int(x) for x in _TS.match(ts.strip()).groups())
    return h * 3600 + m * 60 + s + ms / 1000


def stamp(t: float) -> str:
    t = max(t, 0)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def read(path: str | Path) -> list[dict]:
    """[{'start': s, 'end': s, 'text': '...'}] (multi-line cue text joined with \\n)."""
    raw = Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    cues = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = block.split("\n")
        k = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if k is None:
            continue
        a, b = lines[k].split("-->")
        cues.append({"start": _sec(a), "end": _sec(b.split()[0]), "text": "\n".join(lines[k + 1:]).strip()})
    return cues


def write(path: str | Path, cues: list[dict]) -> str:
    out = "\n".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n"
                    for i, c in enumerate(cues, 1))
    Path(path).write_text(out, encoding="utf-8")
    return str(path)


def from_words(words: list[dict], max_chars: int = 42, max_s: float = 6.0, gap_s: float = 0.8) -> list[dict]:
    """Group timed words [{'w','s','e'}] into subtitle cues."""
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


def spread(text: str, start: float, end: float) -> list[dict]:
    """Words of a piece with no word timing: give each a share of the piece by its length."""
    words = text.split()
    if not words:
        return []
    total = sum(len(w) + 1 for w in words)
    t, out = start, []
    for w in words:
        d = (end - start) * (len(w) + 1) / total
        out.append({"w": w, "s": t, "e": t + d})
        t += d
    return out
