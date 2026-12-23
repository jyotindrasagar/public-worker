@AGENTS.md

# Worker module: layout

- `config/` workers, routing, core rules: changes apply to all projects immediately. This PC's own values: `config/<name>.local.yaml`.
- `worker_module/` the delegation server and the app connector (Python).
- `audio/` music study and sound effects. `color/` shot matching and looks (runs in audio's environment). `transcribe/` local transcription.
- `model/` 3D in Blender: `kit.py` the modeling language, `finish.py` pictures, baking and export, `graph.py` node setups, `looks.py` studios and layers, `render.py` your own scenes (`Learned/3D scenes/`, from `templates/scene.py`).
- `plugin_core/` shared plugin code; each app's plugin is its own branch, checked out in `plugins/<app>`.
- `templates/` starting `.brain/`, domain rules, notes vault and skill file.
- Everything the user teaches lives outside the software: `<work folder>/Learned`, or `Learned/` here when no work folder is set
  (`config/workspace.yaml`). It, `plugins/` and `logs/` are ignored by git. Never commit them or any key.

Code changes to MCP servers take effect in new Claude Code sessions.
