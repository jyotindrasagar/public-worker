"""Entry point used by Claude Code to start the studio connector (one small MCP server for every app)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from worker_module.connector import main  # noqa: E402

if __name__ == "__main__":
    main()
