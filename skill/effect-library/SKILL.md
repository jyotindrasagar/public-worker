---
name: effect-library
description: The user's own library of named effects, transitions, styles and techniques (Premiere, After Effects and other apps), one file per effect. Use whenever the user names or asks for a look, effect, transition, text animation, grade or editing style ("grid reveal", "do that slow push", "use the zoom transition"), when they teach or show how an effect is made, or when they correct how one was done.
---

# Effect library

Files live in `{{LEARNED}}\Effects\`, one effect per file. Load on demand:
never read the whole folder or every file.

1. **Asked for an effect:** call `effect_find` (worker MCP) with the user's words. If the tool is
   missing, run `python -m worker_module.effects find "<words>"` in `{{ROOT}}`.
   Then `effect_read` only the best match and follow its steps and values exactly.
   - Weak or no match: say which taught effect is closest and how you will adapt it, or ask the
     user to teach it. Don't invent a "house" version silently.
2. **User teaches an effect** (shows it, explains it, or approves a version you built): write it
   with the sections in `Effects\_template.md` and save it with `effect_save`, one file per effect,
   under the user's own name for it, their words as aliases. Confirm the file name in one line.
3. **User corrects an effect:** `effect_read`, merge the correction (dated) into the file, save with
   `overwrite=true`. The newest correction wins.
