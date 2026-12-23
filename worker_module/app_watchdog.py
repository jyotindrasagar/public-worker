"""Close a helper app the module opened (e.g. FreeLLMAPI) once nothing has used it for a while.

Run detached by resources.ensure_app():  pythonw app_watchdog.py <pid> <last_use_file> <idle_s>
The module touches <last_use_file> around every request. When the file is older than idle_s,
the app's process tree is stopped and the watchdog exits. Standard library only.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                         creationflags=NOWIN).stdout
    return str(pid) in out


def main() -> None:
    pid, last_use, idle_s = int(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3])
    mark = last_use.with_suffix(".watchdog")
    mark.write_text(str(os.getpid()), encoding="utf-8")
    try:
        while alive(pid):
            try:
                idle = time.time() - last_use.stat().st_mtime
            except OSError:
                idle = 0
            if idle >= idle_s:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)
                break
            time.sleep(15)
    finally:
        try:
            if mark.read_text(encoding="utf-8").strip() == str(os.getpid()):
                mark.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
