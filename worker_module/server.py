"""MCP server: the tools Claude calls to use the worker module from any project."""

from __future__ import annotations

import asyncio
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import __version__, brain, dispatcher, effects, notes, workspace
from .config import MODULE_ROOT

server = MCPServer(
    name="worker",
    version=__version__,
    instructions=(
        "Worker module: hand routine work to other AIs (local Ollama model, Gemini via "
        "Antigravity, a free-model swarm) with each project's rules attached. Before first use "
        f"in a session, read {MODULE_ROOT / 'PLAYBOOK.md'} for when and how to delegate. "
        "You stay the lead: plan, delegate, review, apply."
    ),
)


def _project(project_dir: str) -> Path:
    p = Path(project_dir).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"project_dir does not exist: {p}")
    return p


@server.tool()
async def workers_status() -> list[dict]:
    """List every worker, whether it is ready right now, its strength (1-5), cost, and the
    task kinds it is good for. Call this at the start of a session that will delegate."""
    return await dispatcher.all_status(fresh=True)


@server.tool()
async def delegate(project_dir: str, kind: str, brief: str, complexity: int = 2,
                   tags: list[str] | None = None, files: list[str] | None = None,
                   output: str = "text", output_ext: str = "md",
                   checks: list[str] | None = None, worker: str = "auto",
                   vision: bool = False, private: bool = False,
                   images: list[str] | None = None, retry_of: str | None = None,
                   feedback: str = "") -> dict:
    """Hand ONE self-contained task to another AI. The project's matching rules are attached
    automatically. Nothing is written to the project: the result comes back to you to review.

    project_dir: absolute path of the project (the folder holding .brain/).
    kind: task type, e.g. boilerplate, format, rename, docstring, extract, classify, check,
          draft, content, translate, test_gen, implement, refactor, research,
          summarize_large, review_assist, vision, video_plan, web_research (read-only
          web; Muse first). web_action (posting, account clicks) is refused: lead only,
          after the user approves that exact action (see routing.yaml, AGENTS.md).
    brief: goal, inputs, constraints, and what "done" looks like. Be specific.
    complexity: 1 trivial … 4 hard. 5 is refused: do it yourself.
    tags: topics used to pick rules, e.g. ["code","python"] or ["video","shorts"].
    files: project files to include, "path" or "path:START-END" for a line range.
    output: "text" | "code" (one fenced block) | "json" (validated).
    output_ext: extension for the saved output file, e.g. "py", "json", "md".
    checks: shell commands run in project_dir after the worker answers; {output} is replaced
            by the saved output file path, e.g. "python -m py_compile {output}".
    worker: "auto" or a worker name to force (local, gemini, swarm, …).
    vision/images: image paths (frames, screenshots) the worker must look at.
    private: only use workers that keep data on this PC.
    retry_of + feedback: re-run a rejected task with your specific corrections.
    """
    return await dispatcher.delegate(_project(project_dir), kind, brief, complexity, tags, files,
                                     output, output_ext, checks, worker, vision, private, images,
                                     retry_of, feedback)


@server.tool()
async def swarm(project_dir: str, jobs: list[dict], defaults: dict | None = None) -> dict:
    """Run MANY independent tasks in parallel across the workers (each worker's parallel
    limit applies). Each job is a dict with the same fields as `delegate` (kind, brief,
    complexity, tags, files, output, output_ext, checks, worker…); `defaults` fills in
    fields the jobs leave out. Use only for jobs that don't depend on each other."""
    return await dispatcher.swarm(_project(project_dir), jobs, defaults or {})


@server.tool()
async def task_close(project_dir: str, task_id: str, verdict: str, notes: str = "") -> dict:
    """Record your review of a delegated task: verdict is accepted | revised | rejected.
    Always call this after reviewing; the stats use it to improve routing."""
    return dispatcher.close_task(_project(project_dir), task_id, verdict, notes)


@server.tool()
async def brain_init(project_dir: str, domains: list[str] | None = None) -> dict:
    """Create the project's .brain/ (rules, state, decisions, glossary) from the module's
    templates and link it from the project's CLAUDE.md. Never overwrites existing files.
    domains: starter rule packs, e.g. ["code"], ["video-editing"], ["game-design","code"]."""
    return brain.init(_project(project_dir), domains or [])


@server.tool()
async def rule_add(project_dir: str, domain: str, title: str, why: str,
                   tags: list[str] | None = None, rule: str = "", source: str = "user") -> dict:
    """Record a project rule in .brain/rules/<domain>.md with the next ID.
    Use when the user states a rule, corrects the same thing twice, or a worker keeps
    making the same mistake. domain: global | code | video-editing | … (new names create a
    new file). title: the rule in one line. why: the reason. tags: when it applies.
    rule: optional longer detail. source: user | review | decision."""
    return brain.add_rule(_project(project_dir), domain, title, rule, why, tags or [], source)


@server.tool()
async def brain_status(project_dir: str) -> dict:
    """Show the project's brain: files, rule counts, sizes, and warnings when a file has
    grown too big and should be split or cleaned up."""
    return brain.status(_project(project_dir))


@server.tool()
async def worker_stats(days: int = 30) -> dict:
    """Per-worker results across all projects: tasks, checks passed, accepted/revised/
    rejected, tokens and time. Use it to tune routing.yaml."""
    return dispatcher.stats(days)


@server.tool()
async def effect_find(query: str, kind: str = "", app: str = "", limit: int = 5) -> dict:
    """Find the user's taught effect, transition, style or technique closest to a request
    ("grid reveal", "that slow push with the flash"). Returns names, aliases and one-line
    summaries only, best first, with a score. Call it whenever the user names a look or move,
    then effect_read the best match. kind: effect | transition | style | text | grade | audio
    | technique (optional filter). app: premiere | after-effects | resolve … (optional)."""
    return effects.find(query, kind, app, limit)


@server.tool()
async def effect_read(name: str) -> dict:
    """Full instructions for one effect, by slug, name or alias (closest match if not exact).
    Read only what the current job needs: never the whole library."""
    return effects.read(name)


@server.tool()
async def effect_save(name: str, kind: str, body: str, apps: list[str] | None = None,
                      aliases: list[str] | None = None, tags: list[str] | None = None,
                      summary: str = "", overwrite: bool = False) -> dict:
    """Save what the user just taught as its own file in Learned/Effects/ and rebuild the
    index. One effect per file. body follows Learned/Effects/_template.md (what it looks like, when to
    use it, exact steps and values per app, timing to music, mistakes the user corrected,
    examples). To update an effect: effect_read it, merge the new lesson, save overwrite=true."""
    out = effects.save(name, kind, body, apps, aliases, tags, summary, overwrite)
    return {**out, "github": await asyncio.to_thread(workspace.save, f"Effect: {name}")}


@server.tool()
async def notes_search(query: str, folder: str = "", limit: int = 8) -> dict:
    """Search the user's notes vault (how they work, think and edit; projects; effects) through
    a local full-text index. Returns note names with a short snippet, best first. Use it before
    creative or editing work and whenever the user refers to something they taught before.
    folder: optional, e.g. "How I edit" or "Effects"."""
    return notes.search(query, folder, limit)


@server.tool()
async def notes_read(name: str) -> dict:
    """One note's full text plus the notes it links to and the notes that link to it.
    name: note name or vault path, e.g. "Pacing" or "How I edit/Pacing"."""
    return notes.read(name)


@server.tool()
async def notes_save(path: str, text: str, mode: str = "replace") -> dict:
    """Write what the user taught into the vault, not into private memory. path: relative to
    the vault, e.g. "How I edit/Pacing". mode: replace (whole note) | append (add a dated
    lesson at the end). One idea per note; link related notes with [[name]]; before creating a
    note, notes_search for an existing one to extend. Effects go through effect_save."""
    out = notes.save(path, text, mode)
    return {**out, "github": await asyncio.to_thread(workspace.save, f"Note: {path}")}


def _audio(args: list[str], timeout: int = 900, script: str = "engine.py") -> dict:
    """Runs the audio engine in its own environment, only for this call (nothing stays loaded)."""
    import json, subprocess
    from .config import MODULE_ROOT
    py = MODULE_ROOT / "audio" / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        return {"error": "The audio engine is not installed. Run audio/install.ps1 once."}
    r = subprocess.run([str(py), str(MODULE_ROOT / "audio" / script), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        return {"error": (r.stderr or r.stdout)[-800:]}
    return json.loads(r.stdout)


@server.tool()
async def audio_study(path: str, style: str = "", name: str = "", video: bool = True) -> dict:
    """Study the music and sound of an audio or video file on this PC: tempo (and where it changes),
    beats and bars, the strong hits that keep repeating (cut on those), key (with Camelot code),
    chords per bar, sections and their energy, drums (kick/snare/hi-hat),
    negative space, risers, entries/drops, hits, possible whooshes; for a video also its cuts and
    how they follow the music. Writes a readable note to Learned/Audio/Studies/<name>.md and the raw
    numbers to logs/audio/. Then read the note, compare with [[Audio brain]] and the style, and
    save what it teaches with notes_save (never in private memory). style: an Audio/Styles note."""
    import asyncio
    a = [path] + (["--style", style] if style else []) + (["--name", name] if name else []) + ([] if video else ["--no-video"])
    return await asyncio.to_thread(_audio, ["study", *a])


@server.tool()
async def audio_pitch(path: str, key: str = "") -> dict:
    """The main note of a sound effect (riser, hit, swell...) and, with key (e.g. "F# minor"),
    the semitone shift that puts it on that key's root, fifth or third, smallest first."""
    import asyncio
    return await asyncio.to_thread(_audio, ["pitch", path] + (["--key", key] if key else []), 120)


@server.tool()
async def sfx_find(query: str = "", kind: str = "", seconds: float = 0, key: str = "", count: int = 8) -> dict:
    """Search the user's own sound effect library (local index). query: plain words about the sound
    ("deep cinematic hit", "paper swipe"). kind: whoosh, riser, impact, sub, braam, swell, downer,
    glitch, camera, ui, chime, foley, crowd, water, drone, ambience... seconds: wanted length.
    key: the track's key, so pitched sounds that fit come first. Returns ids for sfx_prepare."""
    import asyncio
    a = ["find", query, "--count", str(count)] + (["--kind", kind] if kind else []) + (["--seconds", str(seconds)] if seconds else []) + (["--key", key] if key else [])
    return await asyncio.to_thread(_audio, a, 120, "sfx.py")


@server.tool()
async def sfx_prepare(out: str, sounds: list[dict], key: str = "", fps: float = 0) -> dict:
    """Make sounds ready for the timeline: trimmed, tuned to key, right length, and LANDING exactly
    at `at` (a riser ends there, a whoosh is loudest there, a hit strikes there). out: folder, normally
    <project>/Claude/sfx. fps: the timeline's. Each sound: {id | file | make, at, seconds?, gain? (dB,
    0 = standard loudness), pan? (-1..1), reverse?, semitones?, why?}. make builds one here when the
    library has nothing: riser, tonal riser, whoosh, impact, sub, swell. Pass the returned `sounds` to
    studio_do <app> `sounds` (Premiere, DaVinci), which puts them on free audio tracks."""
    import asyncio, json, os, tempfile
    fd, f = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            json.dump({"out": out, "key": key, "fps": fps or None, "sounds": sounds}, h)
        return await asyncio.to_thread(_audio, ["prepare", f], 300, "sfx.py")
    finally:
        os.unlink(f)


@server.tool()
async def sfx_moments(study: str) -> dict:
    """Where a studied track (audio_study name) invites a sound: energy jumps, drops, ends of silence,
    each with a suggested type and length in whole bars. Candidates only: pick the few that serve the picture."""
    import asyncio
    return await asyncio.to_thread(_audio, ["moments", study], 60, "sfx.py")


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
