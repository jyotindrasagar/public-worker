# Effects library

Every effect, transition, style or technique the user teaches is its own Markdown file in
this folder (one per file, named by the user's own name for it). Nothing here is loaded up front:
a lead looks things up only when the user names a look or move.

## Using it (any lead: Claude, Codex, Muse...)
1. The user asks for something ("do the grid reveal here", "the slow push from last time").
2. `effect_find` with their words (MCP tool on the `worker` server), or
   `python -m worker_module.effects find "<their words>"` from the module folder.
   It reads only the header of each file and returns the closest names with a score.
3. `effect_read` the best match only, and follow it. If nothing scores well, say which effect
   is the closest and why, or ask the user to teach it.

## Teaching it
When the user shows or explains an effect: write it up with `_template.md`'s sections, then
`effect_save` (one file, the index rebuilds itself). Use the user's name for it, their words
as aliases, and exact values (keyframes, frames, percentages). When they correct it later,
read the file, merge the correction into it (dated, under "The user's corrections"), save
with `overwrite=true`. Never put two effects in one file.

`INDEX.md` lists everything; `_template.md` is the shape of a file (generated; don't edit it by hand).
