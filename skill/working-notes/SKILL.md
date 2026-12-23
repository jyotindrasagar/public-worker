---
name: working-notes
description: The user's notes vault of how they work, think and edit (Obsidian-style linked Markdown in the worker module), searched through a local index. Use before any editing or creative job for this user, whenever they refer to something they taught before ("like I told you", "my usual pacing"), and whenever they explain how they work, think, edit or want things done: that goes into the vault, not into memory.
---

# Working notes

Vault: `{{LEARNED}}\` (open it in Obsidian to browse). `Home.md` is the map.

- **Look things up with the index, not the file system:** `notes_search` (worker MCP), then
  `notes_read` only the notes you need (it also lists linked notes). Without the MCP:
  `python -m worker_module.notes search "<words>"` in `{{ROOT}}`.
- **Effects, transitions, styles:** skill `effect-library` (`effect_find` / `effect_read` / `effect_save`).
- **User teaches or corrects something:** write it to the vault with `notes_save`, not to Claude's
  memory. Search first and extend the existing note (dated line) rather than adding a duplicate.
  One idea per note, the user's words, `[[links]]` to related notes, and a link from `Home.md`
  for any new topic. Confirm in one line which note changed.
- Newer notes win over older notes and over skills; fix the older one when you notice.
