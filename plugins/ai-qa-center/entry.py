"""One Codex MCP command for both native hosts."""

import runpy
import sys
from pathlib import Path

if sys.platform not in ("linux", "win32"):
    raise SystemExit("AI QA Center supports Windows x64 and Linux x86_64.")
root = Path(__file__).resolve().parent
runpy.run_path(
    str(root / ("windows.py" if sys.platform == "win32" else "launcher.py")),
    run_name="__main__",
)
