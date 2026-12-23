"""Close an Ollama server the module started once it has been idle for a while.

Run detached by resources.ensure_ollama():  python ollama_watchdog.py <server_pid> <url> <idle_s>
Idle = no model loaded in Ollama (models already unload after keep_alive). After `idle_s`
seconds idle the server process is stopped and the watchdog exits. Standard library only.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PID_FILE = Path.home() / ".worker-module" / "ollama-watchdog.pid"


def alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return str(pid) in out


def models_loaded(url: str) -> bool | None:
    try:
        with urllib.request.urlopen(url + "/api/ps", timeout=5) as r:
            return bool(json.load(r).get("models"))
    except Exception:
        return None  # server not answering


def main() -> None:
    pid, url, idle_s = int(sys.argv[1]), sys.argv[2], float(sys.argv[3])
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    last_active = time.time()
    try:
        while alive(pid):
            busy = models_loaded(url)
            if busy:
                last_active = time.time()
            elif time.time() - last_active >= idle_s:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                break
            time.sleep(15)
    finally:
        try:
            if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
