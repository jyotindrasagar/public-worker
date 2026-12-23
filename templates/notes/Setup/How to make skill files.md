---
name: How to make skill files
tags: [setup, skills, effects, styles]
---
# How to make skill files

What the user teaches is sorted the moment it is taught, so it can be found by one search and loaded alone.

| The user teaches... | It becomes | Where |
|---|---|---|
| one look, move or transition ("the grid reveal") | an **effect**: exact steps and values, one file | `Effects/` with `effect_save` |
| how a type of edit feels (concert recap, product spot) | a **style**: pacing, shot choice, sound, which effects | `How I edit/Styles/`, music side in `Audio/Styles/` |
| a whole kind of job with its own process | a **skill file**: when to use it, steps, rules, checks | `Skill files/<name>/SKILL.md`, from `templates/skill.md` |
| something true for every edit (pacing, framing) | a **general lesson**, extended rather than repeated | `How I edit/` |
| a standing rule ("never use footage twice") | a **rule**, given to every new project of that kind | `Rules/<domain>.md` |
| facts about one job | a **project note** | `Projects/`, and `<project>/Claude/` |

## Making one
1. Watch or read what the user gives; write what is measurable (frames, percent, beats), not adjectives.
2. Search first: extend what exists. A new style gets its own file even when it is close to an old one; what the two
   share moves up to a general lesson.
3. Use the user's own name for it, their other words as aliases.
4. Keep it short: a lead must be able to load one file and act. Link instead of repeating.
5. After each review round, write what was wrong and what they wanted instead, dated, in that same file. The newest wins.
6. Something seen in two styles is probably general: ask, then lift it.
