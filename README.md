# Public Worker: a worker module for Claude

Claude leads: it plans, splits the work and reviews everything. Cheaper, free or local AIs do the routine work.
Small plugins let Claude work inside your creative apps while they are open. And it learns how *you* work, in plain
files that stay on your PC.

**Windows 10/11.** You need [Claude Code](https://claude.com/claude-code), [Git](https://git-scm.com) and Python 3.12.

## Install
```powershell
git clone https://github.com/jyotindrasagar/public-worker.git worker-module
```
```powershell
powershell -ExecutionPolicy Bypass -File worker-module\install.ps1
```
Then start a new Claude Code session. The installer registers two MCP servers (`worker`, `studio`), makes your empty `Learned`
folder, and installs the plugin for each supported app it finds.

## Creative apps
Say *"connect to my project"* in a normal Claude chat. There is no chat inside the apps.

| App | How it connects |
|---|---|
| Premiere Pro | Window > Extensions > Claude Studio |
| DaVinci Resolve **Studio** (the free version is not supported) | Workspace > Workflow Integrations > Claude Studio |
| After Effects, Photoshop, Illustrator | by itself when the app starts; Window > Extensions > Claude Studio shows it |
| Blender, Cinema 4D, Houdini | by itself when the app starts |
| Unreal Engine 5.9 or later | through its own MCP: turn on Auto Start Server in Editor Preferences > Model Context Protocol |

In Premiere and DaVinci the panel shows your timeline and keeps markers in sync both ways: write what you want on a marker,
and Claude does it at that exact spot. The panel follows the timeline you have open; the pin holds one while you work on another.
Each plugin is on its own branch (`studio/<app>`) and updates once a day.
The plugins listen on `127.0.0.1` only, with a new random token each time.

## 3D in Blender
Describe a thing, and Claude builds it from short lines, one per part, as normal editable Blender modifiers, in your open Blender or
without a window. It checks its own work (closed solids, sizes, floating parts), looks at it from several sides, unwraps and bakes the
textures, and exports glb and fbx at real size for Unreal. Renders can come out in layers (object with alpha, reflections, depth...)
for After Effects and Premiere. There is also age for materials (rust, moss, dirt, snow), houses,
organic shapes from clay, scattering, ready lights and camera moves, toon and ink looks, and rebuilding from a photo. One search covers the 3D
libraries on your PC (add folders in `config/library.local.yaml`) and the free ones online (powered by Poly Haven and ambientCG). Looks you want to reuse become your own scenes: copy `templates/scene.py` to `Learned/3D scenes/`.

## Optional parts
| Part | Install | What it does |
|---|---|---|
| Audio and color | `audio\install.ps1` | Tempo, bars, the strong hits worth cutting on, key, sections. Finds sound effects in your own library, tunes them to the song and lands them on the frame. Matches the color of neighbouring shots in Premiere and DaVinci, with a before/after sheet first. Needs [FFmpeg](https://ffmpeg.org). |
| Transcription | `transcribe\install.ps1` | Local speech to text with word timing (NVIDIA GPU, large download) |
| More AIs | [docs/PROVIDERS.md](docs/PROVIDERS.md) | Add a key or sign in, and it is used automatically |

For sound effects, list your folders in `config/sfx.local.yaml` (see `config/sfx.yaml`). To keep renders, exports, models and
caches off the Windows drive, name a folder in `config/workspace.local.yaml` (see `config/workspace.yaml`) before you install.

## It becomes yours
The module comes without anyone's style. Teach it an effect, an editing style or a rule in your own words and it is
filed in the `Learned` folder as an effect, a style, a note or a skill file, and found again when you ask for it.
`Learned/Setup/How to make skill files.md` explains the sorting. That folder is apart from the software and ignored by git, so updating
or sharing the module never touches or exposes it. To keep a copy online, make it a private repository of your own.

## Keys and privacy
Keys live only in user environment variables, never in files; a commit hook blocks anything that looks like one. Work marked
private goes only to models on your PC. No worker can post, buy or change anything in your accounts.

## License
[MIT](LICENSE): use it, change it and share it freely; keep the copyright notice.
