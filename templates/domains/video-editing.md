# Video editing rules

Starter rules for a script → edit workflow (Premiere Pro / DaVinci Resolve).
Edit, delete or add to them as your editing style becomes clear.

## How work flows in this project
1. **Script** → Claude breaks it into beats/shots (shot list).
2. **Assets** → you say which file is which ("this is the hook clip", "this is the B-roll").
3. **Markers** → you explain the markers and what each one means.
4. **Edit plan** → a timeline plan (cuts, order, text, music, effects) as structured data.
5. **Apply** → the plan is turned into an import file (XML/FCPXML/EDL/OTIO) or a script for
   the editor's scripting API. Claude reviews it before anything touches the timeline.
6. **Look** → frames are exported and checked by a vision model against the plan.

### R-video-editing-001 · Timecodes always as HH:MM:SS:FF with the project frame rate stated
tags: video, editing, timeline
why: Mixed time formats are the most common cause of cuts landing in the wrong place.
added: {{DATE}} · source: starter

### R-video-editing-002 · Never delete or overwrite source media; only reference it
tags: video, editing
why: Source footage is irreplaceable; edits must be reversible.
added: {{DATE}} · source: starter

### R-video-editing-003 · Edit plans are JSON with one entry per clip/event
tags: video, editing, timeline
why: Structured plans can be checked automatically and converted for Premiere or Resolve.
added: {{DATE}} · source: starter

Each entry: `{"track": "V1", "source": "file name", "in": "TC", "out": "TC",
"timeline_at": "TC", "note": "why this cut"}`

### R-video-editing-004 · Every cut in a plan carries a one-line reason
tags: video, editing
why: Lets the review check intent (pacing, hook, payoff), not just positions.
added: {{DATE}} · source: starter

### R-video-editing-005 · Cut on words only from the accurate transcript
tags: video, editing, transcription
why: The quick tier (Parakeet) has coarse 80 ms word times and can drop words. Edits,
subtitles and word-based cuts use `transcribe_accurate` (`.words.json`); check its review
list before cutting on a disputed word.
added: {{DATE}} · source: starter
