import hashlib
import json
import os
import sys
from pathlib import Path

from memory_io import project_root


def pending_review(event):
    session = hashlib.sha256(event["session_id"].encode()).hexdigest()
    data_dir = os.environ.get("CLAUDE_PLUGIN_DATA")
    directory = Path(data_dir) if data_dir else project_root(event["cwd"])
    return directory / f".memory-guard-review-{session}"


if __name__ == "__main__":
    event = json.load(sys.stdin)
    try:
        pending_review(event).unlink()
    except FileNotFoundError:
        sys.exit(0)
    if not event.get("stop_hook_active"):
        print(json.dumps({
            "decision": "block",
            "reason": (
                "Before finishing, consider what the next session needs to avoid this Bash failure. "
                "If you verified a reusable project fact while fixing it, use the memory writer "
                "command from the failure hook to save that fact and the evidence. For a path error, "
                "a verified project-relative location can be useful even for a one-off request. "
                "If saving is disallowed, the fact is already saved, the cause is transient, "
                "or the evidence is inconclusive, finish without "
                "writing. Omit secrets and raw output."
            ),
        }))
