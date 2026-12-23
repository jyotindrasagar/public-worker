"""The effects library: one Markdown file per effect, transition, style or technique the user
teaches. Files are read on demand: `find` matches a request to the closest names using only
the small header of each file, and `read` returns one file's full text.

File layout: Learned/Effects/<slug>.md, starting with a header block:

    ---
    name: Grid reveal
    kind: effect            # effect | transition | style | text | grade | audio | technique
    apps: [premiere, after-effects]
    aliases: [blocky reveal, tile reveal]
    tags: [grid, reveal, collage]
    summary: One line on what it looks like.
    ---

CLI:  python -m worker_module.effects find "blocky grid reveal"
      python -m worker_module.effects read grid-reveal
      python -m worker_module.effects index        (rebuilds Learned/Effects/INDEX.md)
"""

from __future__ import annotations

import datetime as _dt
import difflib
import re
import sys
from pathlib import Path

from .workspace import learned

EFFECTS_DIR = learned("effects")   # part of the notes vault
LIBRARY = EFFECTS_DIR
INDEX = EFFECTS_DIR / "INDEX.md"
NOT_EFFECTS = {"index", "readme", "skill"}
KINDS = ("effect", "transition", "style", "text", "grade", "audio", "technique")


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "effect"


def _list(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    return [v.strip().strip("'\"") for v in value.split(",") if v.strip()]


def _header(path: Path) -> dict:
    """Read only the header block, never the whole body."""
    meta: dict = {"slug": path.stem, "path": str(path)}
    with path.open(encoding="utf-8") as f:
        if f.readline().strip() != "---":
            meta["name"] = path.stem.replace("-", " ")
            return meta
        for line in f:
            line = line.rstrip("\n")
            if line.strip() == "---":
                break
            if ":" in line and not line.startswith(" "):
                key, val = line.split(":", 1)
                val = val.split("  #", 1)[0].strip()
                key = key.strip().lower()
                meta[key] = _list(val) if key in ("apps", "aliases", "tags") else val
    meta.setdefault("name", path.stem.replace("-", " "))
    return meta


def all_headers() -> list[dict]:
    if not LIBRARY.is_dir():
        return []
    return [_header(p) for p in sorted(LIBRARY.glob("*.md"))
            if p.stem.lower() not in NOT_EFFECTS and not p.stem.startswith("_")]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1}


def _score(query: str, meta: dict) -> float:
    q = query.lower().strip()
    names = [meta.get("name", "")] + list(meta.get("aliases", []))
    best_name = max((difflib.SequenceMatcher(None, q, n.lower()).ratio() for n in names), default=0)
    if any(q == n.lower() for n in names):
        best_name = 1.5
    elif any(q in n.lower() or n.lower() in q for n in names if n):
        best_name = max(best_name, 0.9)
    qw = _words(q)
    pool = _words(" ".join(names + list(meta.get("tags", [])) + [meta.get("summary", ""),
                                                                   meta.get("kind", "")]))
    overlap = len(qw & pool) / len(qw) if qw else 0
    # partial word matches: "reveals" ~ "reveal", "zoomin" ~ "zoom"
    fuzzy = 0.0
    for w in qw - pool:
        if any(w.startswith(p) or p.startswith(w) for p in pool if min(len(w), len(p)) >= 4):
            fuzzy += 0.5
    fuzzy = fuzzy / len(qw) if qw else 0
    return round(best_name * 0.6 + overlap * 0.4 + fuzzy * 0.2, 3)


def find(query: str, kind: str = "", app: str = "", limit: int = 5) -> dict:
    """Closest effects for a request, best first, header fields only (no bodies)."""
    hits = []
    for meta in all_headers():
        if kind and meta.get("kind", "") != kind:
            continue
        if app and meta.get("apps") and app.lower() not in [a.lower() for a in meta["apps"]]:
            continue
        hits.append({**meta, "score": _score(query, meta)})
    hits.sort(key=lambda h: h["score"], reverse=True)
    hits = [h for h in hits[:limit] if h["score"] >= 0.25]
    note = ("No effect in the library is close. Ask the user to teach it (then save it), "
            "or say what you would do instead." if not hits else
            "Read only the best match (score near or above 0.6). If it is a weak match, say "
            "which effect you're using and why it is the closest.")
    return {"query": query, "matches": hits, "library_size": len(all_headers()), "note": note}


def read(name_or_slug: str) -> dict:
    """Full text of one effect file, found by slug, name or alias."""
    path = LIBRARY / f"{slugify(name_or_slug)}.md"
    if not path.exists():
        res = find(name_or_slug, limit=1)["matches"]
        if not res:
            raise ValueError(f"No effect called '{name_or_slug}'. Use find first.")
        path = Path(res[0]["path"])
    return {"path": str(path), "text": path.read_text(encoding="utf-8")}


def save(name: str, kind: str, body: str, apps: list[str] | None = None,
         aliases: list[str] | None = None, tags: list[str] | None = None, summary: str = "",
         overwrite: bool = False) -> dict:
    """Write or replace one effect file and rebuild the index."""
    kind = kind.lower().strip()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    LIBRARY.mkdir(parents=True, exist_ok=True)
    path = LIBRARY / f"{slugify(name)}.md"
    if path.exists() and not overwrite:
        raise ValueError(f"{path.name} already exists. Read it, merge what's new into the body, "
                         "and save again with overwrite=true.")
    fmt = lambda xs: "[" + ", ".join(xs or []) + "]"  # noqa: E731
    today = _dt.date.today().isoformat()
    text = (f"---\nname: {name}\nkind: {kind}\napps: {fmt(apps)}\naliases: {fmt(aliases)}\n"
            f"tags: {fmt(tags)}\nsummary: {summary.strip()}\nupdated: {today}\n---\n\n"
            f"{body.strip()}\n")
    path.write_text(text, encoding="utf-8")
    rebuild_index()
    return {"path": str(path), "slug": path.stem, "index": str(INDEX)}


def rebuild_index() -> str:
    rows = all_headers()
    lines = ["# Effects index", "",
             "Generated from the header of each effect file in this folder "
             "(`python -m worker_module.effects index`). Do not edit by hand.",
             "Look things up with the `effect_find` tool or the CLI; read only the file you need.",
             "", "| name | kind | apps | aliases | summary |", "|---|---|---|---|---|"]
    for m in rows:
        lines.append(f"| [[{m['slug']}\\|{m.get('name')}]] | {m.get('kind', '')} | "
                     f"{', '.join(m.get('apps', []))} | {', '.join(m.get('aliases', []))} | "
                     f"{m.get('summary', '')} |")
    if not rows:
        lines.append("| (nothing taught yet) | | | | |")
    INDEX.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(INDEX)


def _main(argv: list[str]) -> None:
    import json
    if not argv or argv[0] not in ("find", "read", "index"):
        print(__doc__)
        return
    if argv[0] == "index":
        print(rebuild_index())
    elif argv[0] == "find":
        print(json.dumps(find(" ".join(argv[1:])), indent=2, ensure_ascii=False))
    else:
        print(read(" ".join(argv[1:]))["text"])


if __name__ == "__main__":
    _main(sys.argv[1:])
