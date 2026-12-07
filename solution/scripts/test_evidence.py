import fcntl
import json
import os
import re

from memory_io import project_root
from memory_writer import create_decision, save_decision


TEST_COMMANDS = {
    "pytest", "python3 -m pytest", "python3 -m unittest", "python3 -m unittest discover",
}


def save_confirmed_test_command(project_dir, record, result):
    """Promote a linked success only when the README names the same test command."""
    command = record["test_command"]
    if isinstance(result, dict):
        result = "\n".join(text for text in (result.get("stdout"), result.get("stderr")) if isinstance(text, str))
    if not isinstance(result, str):
        return
    summary = (r"^Ran [1-9]\d* tests? in [^\n]+\s+OK\s*$" if "unittest" in command
               else r"^(?:=+\s*)?(?:\d+ [\w-]+, )*[1-9]\d* passed\b[^\n]* in [\d.]+s(?:\s*=+)?\s*$")
    if not re.search(summary, result, re.MULTILINE):
        return
    readme = project_dir / "README.md"
    try:
        documentation = readme.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeError):
        return

    # Accept a labeled command or a single shell command directly under a test heading.
    literal = re.escape(command)
    label = rf"^Test command:[ \t]*(?:`{literal}`|{literal})[ \t]*$"
    example = (
        r"^#{1,6} (?:Tests|Testing|Running tests|Run tests)[ \t]*\n(?:[ \t]*\n)*"
        rf"```(?:bash|sh|shell)?[ \t]*\n(?:\$ )?{literal}[ \t]*\n```[ \t]*$"
    )
    if not re.search(rf"(?:{label})|(?:{example})", documentation, re.MULTILINE):
        return

    root = project_root(project_dir)
    directory = project_dir.resolve().relative_to(root)
    source = (f"{directory / 'README.md'} and Bash in session {record['session_id']} at {record['timestamp']}; "
              f"failed call {record['after_failed_tool_use_id']}, successful call {record['tool_use_id']}")
    decision = create_decision(
        f"Verified project test command: {command}",
        "The project README documents this command and it completed successfully after a failed test command.",
        source,
        scope=directory.as_posix(),
    )
    save_decision(root / ".project-memory.json", decision)


def preceding_failure(log, current):
    # Only use adjacent attempts in this session: failure -> current start -> success.
    end = log.seek(0, os.SEEK_END)
    start = max(0, end - 65536)
    log.seek(start)
    if start:
        log.readline()
    found_start = False
    for line in reversed(log.read().splitlines()):
        try:
            previous = json.loads(line)
        except (ValueError, UnicodeError):
            return None
        if not isinstance(previous, dict):
            return None
        if previous.get("session_id") != current["session_id"]:
            continue
        if not found_start:
            if (previous.get("event") != "PreToolUse"
                    or previous.get("tool_use_id") != current["tool_use_id"]):
                return None
            found_start = True
            continue
        if (previous.get("event") == "PostToolUseFailure" and previous.get("tool_name") == "Bash"
                and previous.get("tool_use_id") and previous["tool_use_id"] != current["tool_use_id"]):
            return previous
        break
    return None


def append_event(log_file, record, event):
    terminal = record["event"] in ("PostToolUse", "PostToolUseFailure")
    completed = False
    if terminal and record["tool_name"] == "Bash" and record["tool_use_id"]:
        inputs = event.get("tool_input")
        command = inputs.get("command") if isinstance(inputs, dict) else None
        result = event.get("tool_response")
        unfinished = isinstance(result, dict) and (result.get("interrupted") or result.get("backgroundTaskId"))
        completed = (isinstance(command, str) and not inputs.get("run_in_background")
                     and not event.get("is_interrupt") and not unfinished)
        if completed and command.strip() in TEST_COMMANDS:
            record["test_command"] = command.strip()

    with log_file.open("a+b") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        if completed and record["event"] == "PostToolUse":
            failed = preceding_failure(log, record)
            if failed:
                record["after_failed_tool_use_id"] = failed["tool_use_id"]
                label = failed.get("test_command")
                if isinstance(label, str) and label in TEST_COMMANDS and label != record.get("test_command"):
                    record["failed_test_command"] = label
        log.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
