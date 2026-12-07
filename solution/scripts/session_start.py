import json
import sys
from pathlib import Path

from memory_io import project_root
from memory_reader import send_context

event = json.load(sys.stdin)
cwd = Path(event["cwd"]).resolve()
root = project_root(cwd)
send_context(root, "SessionStart", cwd.relative_to(root))
