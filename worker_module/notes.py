"""The notes vault: an Obsidian-style folder of linked Markdown notes about how the user works,
thinks and edits, plus the effects library (Effects/). Searched through a local SQLite
full-text index instead of walking the file system. The index lives in logs/ (not synced) and
refreshes itself before every search: only notes whose file changed are re-read.

CLI:  python -m worker_module.notes search "how do I pace montages"
      python -m worker_module.notes read "Pacing"
      python -m worker_module.notes reindex
"""

from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

from .config import LOG_DIR
from .workspace import learned

VAULT = learned("notes")
DB = LOG_DIR / "notes-index.sqlite"
LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
SKIP_DIRS = {".obsidian", ".trash", ".git"}


def _conn() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("create table if not exists files(path text primary key, mtime real)")
    c.execute("create virtual table if not exists docs using fts5("
              "path unindexed, title, aliases, tags, body, tokenize='porter unicode61')")
    c.execute("create table if not exists links(src text, dst text)")
    return c


def _notes() -> list[Path]:
    if not VAULT.is_dir():
        return []
    return [p for p in VAULT.rglob("*.md") if not (SKIP_DIRS & set(p.relative_to(VAULT).parts))]


def _rel(p: Path) -> str:
    return p.relative_to(VAULT).as_posix()


def _parse(text: str) -> tuple[dict, str]:
    meta: dict = {}
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].splitlines():
                if ":" in line and not line.startswith(" "):
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.split("  #", 1)[0].strip().strip("[]")
            text = text[end + 4:]
    return meta, text


def refresh() -> int:
    """Re-read notes that changed since the last search. Returns how many were updated."""
    c = _conn()
    seen = {}
    changed = 0
    known = dict(c.execute("select path, mtime from files"))
    for p in _notes():
        rel, mt = _rel(p), p.stat().st_mtime
        seen[rel] = mt
        if known.get(rel) == mt:
            continue
        meta, body = _parse(p.read_text(encoding="utf-8", errors="replace"))
        c.execute("delete from docs where path=?", (rel,))
        c.execute("delete from links where src=?", (rel,))
        c.execute("insert into docs values(?,?,?,?,?)",
                  (rel, meta.get("name") or p.stem, meta.get("aliases", ""),
                   meta.get("tags", ""), body))
        for target in set(LINK.findall(body)):
            c.execute("insert into links values(?,?)", (rel, target.strip().lower()))
        c.execute("insert or replace into files values(?,?)", (rel, mt))
        changed += 1
    for rel in set(known) - set(seen):
        c.execute("delete from docs where path=?", (rel,))
        c.execute("delete from links where src=?", (rel,))
        c.execute("delete from files where path=?", (rel,))
        changed += 1
    c.commit()
    c.close()
    return changed


def _fts_query(q: str) -> str:
    words = [w for w in re.findall(r"[\w]+", q.lower()) if len(w) > 1]
    return " OR ".join(f'"{w}"*' for w in words)


def search(query: str, folder: str = "", limit: int = 8) -> dict:
    """Best-matching notes with a short snippet each (no full bodies)."""
    refresh()
    fq = _fts_query(query)
    if not fq:
        return {"query": query, "matches": []}
    c = _conn()
    rows = c.execute(
        "select path, title, snippet(docs, 4, '«', '»', ' … ', 14), "
        "bm25(docs, 0, 8.0, 6.0, 3.0, 1.0) as r from docs where docs match ? order by r limit ?",
        (fq, limit * 3)).fetchall()
    c.close()
    out = [{"note": p, "title": t, "snippet": s.replace("\n", " "), "rank": round(-r, 2)}
           for p, t, s, r in rows if not folder or p.lower().startswith(folder.lower().strip("/"))]
    return {"query": query, "matches": out[:limit],
            "note": "Read only the notes you need with notes_read."}


def _resolve(name: str) -> Path:
    name = name.strip().removesuffix(".md")
    direct = VAULT / f"{name}.md"
    if direct.exists():
        return direct
    for p in _notes():
        if p.stem.lower() == Path(name).name.lower():
            return p
    hits = search(name, limit=1)["matches"]
    if hits:
        return VAULT / hits[0]["note"]
    raise ValueError(f"No note called '{name}'. Use notes_search.")


def read(name: str) -> dict:
    """One note's full text, the notes it links to, and the notes that link to it."""
    refresh()
    p = _resolve(name)
    rel = _rel(p)
    c = _conn()
    back = [r[0] for r in c.execute("select distinct src from links where dst=? or dst=?",
                                    (p.stem.lower(), rel.removesuffix(".md").lower()))]
    c.close()
    text = p.read_text(encoding="utf-8")
    return {"note": rel, "text": text, "links_to": sorted(set(LINK.findall(text))),
            "linked_from": sorted(back)}


def save(path: str, text: str, mode: str = "replace") -> dict:
    """Write a note (path relative to the vault, e.g. 'How I edit/Pacing'). mode: replace |
    append (adds text at the end, e.g. a dated lesson)."""
    rel = path.strip().replace("\\", "/").removesuffix(".md") + ".md"
    p = (VAULT / rel).resolve()
    if VAULT.resolve() not in p.parents:
        raise ValueError("Notes must stay inside the vault.")
    p.parent.mkdir(parents=True, exist_ok=True)
    if mode == "append" and p.exists():
        old = p.read_text(encoding="utf-8").rstrip("\n")
        p.write_text(old + "\n\n" + text.strip() + "\n", encoding="utf-8")
    elif mode in ("replace", "append"):
        p.write_text(text.strip() + "\n", encoding="utf-8")
    else:
        raise ValueError("mode is replace or append")
    refresh()
    return {"note": _rel(p), "path": str(p)}


def _main(argv: list[str]) -> None:
    import json
    if not argv or argv[0] not in ("search", "read", "reindex"):
        print(__doc__)
    elif argv[0] == "reindex":
        if DB.exists():
            DB.unlink()
        print("indexed", refresh())
    elif argv[0] == "search":
        print(json.dumps(search(" ".join(argv[1:])), indent=2, ensure_ascii=False))
    else:
        r = read(" ".join(argv[1:]))
        print(r["text"], "\n\nlinks to:", r["links_to"], "\nlinked from:", r["linked_from"])


if __name__ == "__main__":
    _main(sys.argv[1:])
