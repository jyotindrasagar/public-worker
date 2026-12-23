"""Devanagari words -> Hinglish (Hindi written in English letters), one word for one word,
so word timings carry over unchanged.

Main path: a fast cloud language model (config: models.yaml `hinglish.worker`, a worker from
config/workers.yaml; default Groq). It writes everyday Hinglish ("hai", "nahi", "kya") and
returns English loanwords in normal spelling ("रिकॉर्डेड" -> "recorded"). The second model's
version of the same piece (which already writes English words in Latin) is passed as a hint.
Fallback (offline, rougher): rule-based transliteration.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from worker_module.config import env  # noqa: E402

PROMPT = """Transliterate Hindi into Hinglish: write every Devanagari word in English (Latin)
letters, the way Indians type Hindi in WhatsApp. Do NOT translate the meaning. NO Devanagari
characters may remain in your answer.
Rules:
- Exactly one output item per input item, same order. Never merge, split or drop items.
- Common spellings: hai, hain, nahi, kya, mein, main, hum, aap, ki, ke, ka, bhi, ho, toh, yaar,
  mujhe, kuch, kar, raha, chahiye, theek, accha.
- English words written in Devanagari go back to normal English spelling
  (रिकॉर्डेड -> recorded, शॉर्ट्स -> shorts, वीडियो -> video, ओब्वियसली -> obviously).
- Words already in English letters stay as they are. Keep punctuation attached to its word.
- Video/editing words stay English: बी रोल -> B roll (two items: "B", "roll"), एडिट -> edit,
  कट -> cut, शॉट -> shot, हुक -> hook, टेक्स्ट -> text, विजुअल्स -> visuals, फुटेज -> footage.
Example: ["मुझे", "बी", "रोल", "भेज", "दो,", "ठीक", "है?"] -> ["mujhe", "B", "roll", "bhej", "do,", "theek", "hai?"]
Reference (another model's version of the same audio; its English words show the speaker's
English): {hint}
Input (JSON array of {n} items): {words}
Reply with only a JSON array of {n} strings."""


def _cfg() -> dict:
    m = yaml.safe_load((Path(__file__).parent / "models.yaml").read_text(encoding="utf-8"))
    return m.get("hinglish", {})


def _worker(name: str) -> dict:
    w = yaml.safe_load((ROOT / "config" / "workers.yaml").read_text(encoding="utf-8"))["workers"]
    return w[name]


def _parse(text: str, words: list[str]) -> list[str] | None:
    m = re.search(r"\[.*\]", text or "", re.S)
    try:
        out = json.loads(m.group()) if m else None
    except ValueError:
        return None
    if not isinstance(out, list) or len(out) != len(words) or not all(isinstance(x, str) for x in out):
        return None
    out = [x.strip() or w for x, w in zip(out, words)]
    left = sum(1 for x in out if DEVA.search(x))
    if left > max(1, len(out) // 20):  # model mostly ignored the task: reject the reply
        return None
    return [rule_based(x) if DEVA.search(x) else x for x in out]  # stragglers: offline rules


def _ollama(words: list[str], hint: str, worker: dict) -> list[str] | None:
    """Local model: takes the machine-wide GPU lease (idle models are unloaded first)."""
    from worker_module import resources
    if not resources.ensure_ollama():
        raise ConnectionError("Ollama server could not be started")
    opts = dict(worker.get("options") or {})
    think = opts.pop("think", False)
    opts["temperature"] = 0
    body = json.dumps({"model": worker["model"], "stream": False, "think": think, "options": opts,
                       "keep_alive": resources.settings()["ollama_keep_alive"], "format": "json",
                       "messages": [{"role": "user", "content": PROMPT.format(
                           hint=hint or "(none)", words=json.dumps(words, ensure_ascii=False), n=len(words))
                           + '\nReply as {"words": [...]}.'}]}).encode()
    req = urllib.request.Request(worker["base_url"].rstrip("/") + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with resources.gpu_job(f"ollama:{worker['model']}", int(worker.get("vram_mb", 0))):
        with urllib.request.urlopen(req, timeout=worker.get("timeout_s", 300)) as r:
            text = json.load(r)["message"]["content"]
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            text = json.dumps(next((v for v in obj.values() if isinstance(v, list)), None))
    except ValueError:
        pass
    return _parse(text, words)


def _llm(words: list[str], hint: str, worker: dict) -> list[str] | None:
    if worker.get("type") == "ollama":
        return _ollama(words, hint, worker)
    base = (worker.get("base_url") or env(worker.get("base_url_env", "")) or "").rstrip("/")
    key = env(worker["key_env"]) if worker.get("key_env") else None
    body = json.dumps({"model": worker["model"], "temperature": 0, "messages": [{"role": "user",
        "content": PROMPT.format(hint=hint or "(none)", words=json.dumps(words, ensure_ascii=False), n=len(words))}]}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "worker-module/1.0"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(base + "/chat/completions", data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=worker.get("timeout_s", 120)) as r:
        text = json.load(r)["choices"][0]["message"]["content"] or ""
    return _parse(text, words)


DEVA = re.compile(r"[\u0900-\u097F]")
_RULES = [("ॉ", "o"), ("ऑ", "o")]


def rule_based(word: str) -> str:
    """Offline fallback: ITRANS, lower-cased, nasal marks and the final inherent 'a' tidied."""
    if not re.search(r"[ऀ-ॿ]", word):
        return word
    from indic_transliteration import sanscript as s
    for a, b in _RULES:
        word = word.replace(a, b)
    t = s.transliterate(word, s.DEVANAGARI, s.ITRANS)
    t = t.replace(".N", "n").replace("M", "n").replace(".n", "n").replace("~N", "n").replace("~n", "n")
    t = t.replace("RRi", "ri").replace("x", "ksh").replace("GY", "gy")
    t = t.lower().replace("aa", "aa")
    core = re.match(r"^(.*?)([^\w]*)$", t)
    stem, tail = core.group(1), core.group(2)
    if len(stem) > 2 and stem.endswith("a") and stem[-2] not in "aeiou":
        stem = stem[:-1]  # inherent vowel at word end is not spoken in Hindi
    return stem + tail


def convert_pieces(pieces: list[dict], progress=lambda m: None) -> tuple[list[list[str]], str]:
    """pieces: [{"words": [devanagari words], "hint": second-model text}]. Returns the
    Hinglish words per piece (same counts) and which method(s) were used.
    Tries models.yaml hinglish.workers in order (local Ollama first), then offline rules."""
    cfg = _cfg()
    chain = []
    for name in cfg.get("workers", []):
        try:
            chain.append((name, dict(_worker(name), name=name)))
        except Exception:
            pass
    dead: set[str] = set()
    used: list[str] = []
    out = []
    batch = int(cfg.get("batch_words", 80))
    i = 0
    while i < len(pieces):
        group, n = [], 0
        while i < len(pieces) and (not group or n + len(pieces[i]["words"]) <= batch):
            group.append(pieces[i]); n += len(pieces[i]["words"]); i += 1
        words = [w for p in group for w in p["words"]]
        hint = " | ".join(p.get("hint", "") for p in group)
        res, by = None, "offline rules"
        for name, worker in chain:
            if name in dead or not words:
                continue
            for _ in range(2):  # a reply with the wrong word count gets one retry
                try:
                    res = _llm(words, hint, worker)
                except Exception as exc:  # noqa: BLE001
                    progress(f"hinglish: {name} unavailable ({exc.__class__.__name__}), trying next")
                    dead.add(name)
                    break
                if res:
                    break
            if res:
                by = name
                break
        if not res:
            res = [rule_based(w) for w in words]
        if words and by not in used:
            used.append(by)
        k = 0
        for p in group:
            out.append(res[k:k + len(p["words"])]); k += len(p["words"])
    return out, " + ".join(used) or "none"
