import json
import sys
from pathlib import Path

from memory_io import project_root
from memory_reader import send_context

event = json.load(sys.stdin)
cwd = Path(event["cwd"]).resolve()
project_dir = project_root(cwd)
file_path = event["tool_input"].get("file_path")
if isinstance(file_path, str) and file_path.strip():
    try:
        relative_file = (cwd / file_path).resolve().relative_to(project_dir)
    except (OSError, ValueError, RuntimeError):
        sys.exit(0)
    send_context(project_dir, "PreToolUse", relative_file.parent, relative_file, event.get("tool_name"))
