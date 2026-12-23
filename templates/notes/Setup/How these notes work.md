---
name: How these notes work
tags: [setup, notes, memory]
---
# How these notes work

The user wants what they teach kept here as notes they can read and improve, not in an AI's
private memory. ([[Home]])

- **Who it is for:** the AI, not the user. The user won't open or read these; the vault and its
  links exist so a lead finds the right fact fast through the index, with few tokens, instead of
  walking Windows folders. Write terse: facts, numbers, rules; no explaining to a human reader.
- One idea per note, short, in the user's words where possible. Link related notes with `[[ ]]`.
- New lesson about an existing idea: add it to that note (dated), don't start a duplicate.
- A correction replaces the old line; keep a dated line under "Changed" if the reason matters.
- Effects, transitions and styles each get their own note in `Effects/` (tool `effect_save`).
- Search: `notes_search` (worker MCP) or `python -m worker_module.notes search "<words>"`.
  The index is local SQLite full-text search in `logs/notes-index.sqlite`; it updates itself
  before every search, only re-reading notes that changed. Nothing leaves the PC.
- The vault is the user's own: git ignores it, so it never leaves this PC with the module.
