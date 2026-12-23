"""Connect the worker module to a lead AI, so whichever app you run becomes the lead.

    python connect_lead.py muse      # Muse Code: writes ~/.config/muse/settings.json
    python connect_lead.py claude    # Claude Code: prints the `claude mcp add` commands
    python connect_lead.py chatgpt   # explains what ChatGPT needs

The lead gets the `worker` and `transcribe` tools. WORKER_MODULE_LEAD tells the dispatcher who
the lead is, so the lead never delegates to itself; everything else is ranked by strength in
config/workers.yaml and routed by config/routing.yaml, exactly as when Claude leads.
Rules for any lead: AGENTS.md (and PLAYBOOK.md). No keys are written by this script.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def servers(lead: str) -> dict:
    return {
        "worker": {"command": str(ROOT / ".venv" / "Scripts" / "python.exe"),
                   "args": [str(ROOT / "run_server.py")], "env": {"WORKER_MODULE_LEAD": lead}},
        "transcribe": {"command": str(ROOT / "transcribe" / ".venv" / "Scripts" / "python.exe"),
                       "args": [str(ROOT / "transcribe" / "server.py")],
                       "env": {"TRANSCRIBE_NATIVE_PROVIDER": "cu12", "WORKER_MODULE_LEAD": lead}},
    }


def connect_muse() -> None:
    path = Path.home() / ".config" / "muse" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.setdefault("schema_version", 1)
    mcp = data.setdefault("mcp_servers", {})
    for name, s in servers("muse").items():
        # optional: a server that fails to start must not abort Muse's run
        mcp[name] = {"transport": "stdio", "command": s["command"], "args": s["args"],
                     "env": s["env"], "enabled": True, "mode": "optional"}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Muse Code connected: {path}")
    print("Start it in a project folder with:  muse   (it reads AGENTS.md there)")


def connect_claude() -> None:
    for name, s in servers("claude").items():
        env = " ".join(f"-e {k}={v}" for k, v in s["env"].items())
        print(f'claude mcp add --scope user {env} {name} -- "{s["command"]}" ' + " ".join(f'"{a}"' for a in s["args"]))


def connect_chatgpt() -> None:
    print("ChatGPT (desktop or web) only connects to MCP servers over HTTPS on the internet, not to")
    print("programs on this PC. Using it as the lead would mean exposing this module through a tunnel,")
    print("which puts your machine on the internet. Not set up on purpose; ask Claude if you want it.")


if __name__ == "__main__":
    target = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
    {"muse": connect_muse, "claude": connect_claude, "chatgpt": connect_chatgpt}.get(
        target, lambda: print(__doc__))()
