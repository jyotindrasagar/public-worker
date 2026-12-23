# Claude Studio for Premiere Pro

One plugin of the worker module, on its own branch (`studio/premiere`). The module checks it out into
`plugins/premiere`, installs it into Premiere's extension folder and keeps it current
(`worker_module/plugins.py`). Open it with Window > Extensions > Claude Studio.

- `index.html`, `studio.css`, `studio.js`: the panel (player, markers, Timeline Bank).
- `live.js`: the engine. Keeps everything for a project in `<project folder>/Claude/`, syncs markers,
  renders versions, and answers the connector on 127.0.0.1 with a fresh token per run
  (`logs/studio/premiere.json` in the module).
- `host.jsx`: the Premiere side. `commands.cjs`: the commands Claude can use. `logic.js`: time rules.

Markers: times are timeline times on whole frames. A render keeps the cut it was made from, so a marker
made on an older render is placed on the same shot of the current cut, or reported when the shot is gone.

After a change: `node test.js`, `node test-markers.js`, `node test-live.js`; commit and push this branch;
then `python -m worker_module.plugins install premiere` in the module, and reopen the panel.
