# Worker Module: Playbook for Claude

You are the **lead**. The user tells you what they want; you decide how to split it, who
does each piece, and whether the result is good enough. Workers never touch the project:
results come back to you, you review, you apply.

## 1. Session start (in any project that uses the module)
1. If the project has `.brain/`, read `.brain/INDEX.md`, `rules/global.md`, `state.md`.
   If not and the work will last more than a session, offer `brain_init` with fitting
   domains (`code`, `video-editing`, `game-design`, `design`, `writing`).
2. Before the first delegation, call `workers_status` once to see who is ready.

## 2. Should this be delegated? (decide in seconds, not paragraphs)
Delegate when ALL are true:
- The piece is **self-contained** with a clear "done" (you can write the brief in < 10 lines).
- Writing the brief + reviewing the result costs **less than doing it yourself**.
- The result is **checkable**: by a command (compile, test, lint, JSON valid) or by a quick read.

Keep it yourself when: difficulty 5, architecture or design decisions, a bug you don't yet
understand, rules and state edits, the user flagged it high-priority and hard to check,
or it's a few lines you'd write faster than the brief.

Good delegation targets: bulk/repetitive work (10 descriptions, 30 test cases), reading or
summarizing large material, boilerplate, format conversions, first drafts, extraction,
looking at images/frames (vision), research.

## 3. Choosing difficulty (sets which workers are allowed)
| complexity | meaning | typical worker |
|---|---|---|
| 1 | trivial: rename, format, extract a field | local |
| 2 | easy: boilerplate, docstrings, simple drafts | local / swarm |
| 3 | medium: a function from a clear spec, tests, summaries | swarm / gemini |
| 4 | hard: multi-file feature, research, vision analysis | gemini (high effort) |
| 5 | critical | **you** (refused by the dispatcher) |

Pass `worker` only to force one; otherwise leave `auto`. Use `private: true` for anything
the user wouldn't want to leave this PC (it routes to local only).

## 4. Writing a brief
Goal (1 line) · Inputs (which files / data) · Constraints · Output shape · Done when.
Give `tags` so the right project rules are attached (`["code","python"]`, `["video","timeline"]`).
Prefer `output: "code"` or `"json"` + `checks` so bad output is rejected before you read it:
- Python: `python -m py_compile {output}` · tests: `pytest -q tests/test_x.py`
- JSON: automatic with `output: "json"` · anything else: a small validator script in the project.

## 5. Review loop
- Checks failed or format error → `delegate(..., retry_of=<task_id>, feedback="<exact fix>")`,
  at most **2** retries, then do it yourself.
- Checks passed → read the output against the brief and the rules. Then apply it yourself.
- Always finish with `task_close(task_id, accepted | revised | rejected, notes)`.
- If you had to fix the same kind of thing twice → `rule_add` (source: review) so the next
  worker gets it right.

## 6. Swarm (parallel)
For many independent pieces, one `swarm` call with a `jobs` list and shared `defaults`.
Review the results that passed checks first, then retry the failures in one more swarm.
Don't swarm steps that depend on each other.

## 7. Rules: the smart rule system
- User says "always / never / from now on / make that a rule" → `rule_add` immediately
  (source: user), in the right domain file, with tags for when it applies. Confirm in one line.
- User corrects the same thing twice → propose a rule, add it on their OK.
- A real decision → add an entry to `.brain/decisions.md` (and a rule if it limits future work).
- Keep `state.md` current at the end of meaningful work.
- When `brain_status` warns a file is over its cap → split by topic, merge duplicates, delete
  dead rules. Only you write rules; worker-suggested rules need your check first.

## 8. Vision and media work (e.g. video editing)
- Export frames/screenshots to files, pass them as `images` with `kind: "vision"`.
- Edit plans as JSON (see the video-editing rules), validated by a check, reviewed by you,
  then converted to the editor's import format or scripting API by you.

- **Transcription** (MCP server `transcribe`, all local, English):
  - `transcribe_quick`: Parakeet. Meetings, notes, documents. Text in paragraphs, no
    timing, about 50x faster than real time. Not for editing.
  - `transcribe_accurate`: for editing and subtitles. Cohere Transcribe 2 gives the words,
    Parakeet cross-checks them, WhisperX times every word. Runs in the background; poll
    `transcribe_job`. Writes `.words.json`, `.srt`, `.vtt`, `.transcript.txt` beside the media.
    Read the `review` list (places the two models disagree) before cutting on those words.
    WhisperX runs on the GPU only (it refuses to run without CUDA, so the CPU stays free).
    On the first real use, check a few cut points by ear.
- **Hindi** (`language: "hi"` on either transcribe tool; English is the default, only these two):
  output is always **Hinglish** (Hindi in English letters), never Devanagari.
  - Quick: Qwen3-ASR, then the words converted to Hinglish.
  - Accurate, in stages, one model on the GPU at a time: Qwen3-ASR writes the Hindi in pieces
    of 10 s or less; Whisper large-v3 writes the same pieces; they are compared piece by piece
    (English-vs-Devanagari spellings of the same word count as agreeing), and pieces that
    differ are listed in `review` with the differing words; WhisperX times every Hindi word;
    then each word is converted to Hinglish one for one, so the timing carries over.
  - Hinglish conversion: local Ollama Qwen 3.5 first, Groq if that fails (text only), offline
    rules last. Result field `script` says which ran.
  - English mode never loads any Hindi model.
- **Every transcript is an SRT too** (quick and accurate, English and Hinglish), so any editor
  imports it in one step.
- **Translation** (`translate_srt`): `hi-en` (Hinglish/Hindi -> English, `.en.srt`) or `en-hi`
  (English -> Hinglish, `.hinglish.srt`). Line by line: every line keeps its start and end time,
  so the English subtitles sit exactly where the Hindi was spoken. Gemini translates (best at
  language, uses no local GPU or RAM); local Qwen 3.5 only if Gemini is down.
- **Grunt work on transcripts** (`edit_srt`): capitalise line starts, mark nouns, colour names,
  remove fillers... always the LOCAL model, never Claude's time. Timings untouched.
- **Studying a reference video** (`study_video`): ask the user for the folder every time, never
  drive C. ffmpeg (GPU decode) finds every cut with its frame number, exports frames (5/s up to
  40 s, else one per shot plus every 2 s of long shots), deletes near-duplicates; colours and
  audio are measured; local Qwen 3.5 vision describes each frame; writes study.md + study.json.
  Song identification is not available offline.
- **One at a time:** the transcribe server runs its jobs in order, and every local model takes
  the GPU lease, so two models are never loaded together (config/resources.yaml `ollama_env`).
- **Local GPU** (config/resources.yaml): one local model job at a time across the module.
  A model unloads 2 minutes after its last use, or at once when a different local model needs
  the GPU (a busy model finishes first). Batch work stage by stage: every file through one
  model, then the next. Cloud workers are not limited. `local_resources` shows the GPU,
  `unload_local_models` frees it before heavy app work.
  Ollama runs only when needed: the module starts its hidden server for a job, models unload
  2 minutes after use, and the server closes itself after 5 idle minutes. Never the desktop app.

- **Plug and play:** workers with `enabled: auto` switch on by themselves once their API key
  (user environment variable) or account sign-in exists; until then they are skipped instantly.
  Top providers (OpenAI, Anthropic, Google AI, xAI, Mistral, Cerebras, Meta API) are pre-wired, and
  so are Codex (ChatGPT account) and Claude Code CLI. How-to: docs/PROVIDERS.md.
- **muse = Muse Code CLI (Meta; needs the Muse Code plan or META_API_KEY).** First choice for research, web lookups
  (`web_research`), summaries and small agent jobs; sign in once with `muse login`, allowance
  with `muse usage`. Runs headless (`muse exec`), sandbox on, approvals off, web search on.
- **Any app can lead.** `python connect_lead.py muse` (or claude) gives that app the worker and
  transcribe tools; AGENTS.md holds the rules every lead follows. The lead never delegates to
  itself (WORKER_MODULE_LEAD). ChatGPT can't reach programs on this PC without a tunnel.
- **Account actions are lead-only.** `web_action` (post, message, click inside an account, buy)
  is refused by the dispatcher; the lead does it only after the user approves that exact action.
- **swarm = FreeLLMAPI desktop app.** The module opens it minimised when a swarm job comes in
  (~10 s, ~270 MB RAM) and closes it after 5 unused minutes; never at Windows start. If the user
  opened it themselves it is used but left open. More capacity = more provider keys added inside
  FreeLLMAPI, not another router (OmniRoute pools the same free tiers).
- **Cloud API workers** (keys only in user environment variables, never in files):
  `groq` (GPT-OSS 120B, under a second, free tier with per-minute caps), `openrouter`
  (free models only; few requests per day), `nvidia` (NIM free credits,
  Nemotron 3 Ultra). They join `swarm` and `gemini` in the routing chains; none use local GPU or CPU.

- **Notes vault (the Learned folder, skill `working-notes`):** how the user works, thinks and edits, as linked
  Obsidian-style notes; `Home.md` is the map. The user wants lessons kept here, not in memory.
  `notes_search` uses a local SQLite full-text index (`logs/notes-index.sqlite`, refreshed before every
  search, only changed notes re-read), so never walk the folders. `notes_read` gives a note plus its links
  and backlinks; `notes_save` writes (replace, or append a dated lesson). Search before adding; one idea
  per note. CLI: `python -m worker_module.notes search|read|reindex`.
- **Effects library (`Learned/Effects/`, skill `effect-library`):** one note per effect, transition, style
  or technique the user teaches, under their own name, every other name they use as `aliases`. Loaded on
  demand only: `effect_find` matches a request to the closest names from the headers alone, then
  `effect_read` the best one and follow it exactly. Teaching: `_template.md` sections, `effect_save`
  (index rebuilds itself); corrections are merged in dated with `overwrite=true`.
- **Skill files (`templates/skill.md`):** a kind of job or style the user teaches (event recap, product spot...)
  gets its own skill file; how to decide between an effect, a style, a skill and a general lesson is in
  `Setup/How to make skill files.md` in the Learned folder. Everything learned belongs to the user, lives outside the module and is never published.
- **Sound effects (`sfx_*` tools, local):** `sfx_find` searches the user's own library (folders in
  `config/sfx.local.yaml`) by words, kind, length and the track's key. `sfx_moments <study>` lists where a
  studied track invites a sound; pick the few that serve the picture. `sfx_prepare` trims, tunes and times each
  one so it LANDS on its frame, and can build risers, whooshes, impacts, subs and swells; then
  `studio_do premiere|davinci sounds` puts them on free audio tracks. Look at the picture first: a whoosh needs
  movement, a hit needs something that lands.
- **3D (`studio_model*`, `studio_nodes`, Blender):** `studio_model_help` once, then `studio_model` with short lines, one part each; look with
  `studio_model_look` after every round and judge by eye (`clay` first, for the shape); `edit` sends only changed lines. Materials take their
  age as keys (wear, dirt, rust, stain, moss, dust, wet, snow), `scatter` puts many things on a surface, `land` makes ground.
  `studio_model_shot` renders a finished picture or movie: ready lights, camera moves, fog, layers for After Effects; its `check` says in
  numbers what is weak. `studio_model_match` finds the camera of a photo and puts the model next to it. `studio_model_export` does UVs,
  baking and glb/fbx for Unreal. In scenes of your own the same pieces are `model/shots.py` (rig, frame, move, fog, judge), `scatter.py`, `ageing.py`.
  More words of the language: `building` (whole houses), `clay` (organic shapes), `asset NAME` and `tex=NAME` (libraries). `look=toon` or `ink` draws instead.
- **3D libraries (`studio_library`):** one search over everything: Blender's asset libraries and packs on this PC, texture and sky folders
  (`config/library.local.yaml`), Poly Haven and ambientCG. Look at the preview, use the name. Library things stay in their own files and are only pointed
  at, so projects stay small; sharpness and detail are chosen when rendering, by distance. `get=` hands the files to another app.
- **Heavy scenes (`studio_3d_weight`):** works on any Blender project of the user. Reports what weighs most; `fix` only does what cannot change
  the picture (equal meshes become one, like Alt+D). Node setups (geometry nodes, procedural materials) are written with `model/graph.py`; `studio_nodes` looks any node up.
- **Colour (`studio_color_*`, local, Premiere and DaVinci Studio):** `studio_color_plan` measures the shots on the open timeline and
  works out one exact correction each so neighbours match; it changes nothing and returns a before/after sheet. Judge the sheet by
  eye, then `studio_color_apply`. It has no style of its own: looks and targets come from the user or their notes.
- **Claude Studio (the creative apps):** one connector for every app, one small plugin inside each. There is
  no chat in the apps: the user talks here and says "connect to <project>".
  - `studio_connect` first: it links this chat to the project and returns its style, skill file, notes, last
    edits and open markers. Read the skill file, then `studio_help <app>` (commands load only when asked) and
    `studio_do`. `studio_code` runs a script for anything the commands lack. Premiere and DaVinci need
    the panel open (Window > Extensions, or Workspace > Workflow Integrations > Claude Studio). After Effects,
    Photoshop, Illustrator, Blender, Cinema 4D and Houdini connect by themselves when they start.
  - Markers are the user's instructions: work each at its exact time. Premiere: two-way (name, notes, colour,
    length, chapter). DaVinci is the same; markers in the other apps are only read.
  - Context lives in the project: `<project folder>/Claude/` (`project.json`, timelines, `changes.jsonl`,
    `versions/`, `exports/`, `frames/`). Style facts go to that style's own skill file, set with `studio_save`;
    general lessons (pacing, framing) go to the notes vault. A new style gets a new skill file.
  - Each plugin has its own branch, listed in `config/plugins.yaml`, checked out in `plugins/<app>`. Updates are
    checked once a day; `python -m worker_module.plugins update` does it now. To change one: edit in
    `plugins/<app>`, run its tests, commit and push that branch, then `... plugins install <app>`; the user
    reopens the panel.
  - Placing footage in Premiere sends the clip's own sound to an empty lane and removes it, because Premiere
    otherwise drops it onto the music.

- Add/enable an AI: `config/workers.yaml` (keys only via environment variables).
- Change who does what: `config/routing.yaml`.
- Rules for every worker in every project: `config/core-rules.md`.
- Use `worker_stats` to see which workers get accepted, and adjust routing from real numbers.
Changes to these files apply to all projects immediately (code changes need a new session).
