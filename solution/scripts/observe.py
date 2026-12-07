import json
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

from memory_io import project_root
from memory_writer import create_decision, save_decision
from test_evidence import append_event, save_confirmed_test_command

event = json.load(sys.stdin)

cwd = Path(event["cwd"]).resolve()
project_dir = project_root(cwd)
log_file = cwd / ".memory-events.jsonl"

record = {
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "session_id": event["session_id"],
    "event": event["hook_event_name"],
    "tool_name": event.get("tool_name"),
    "tool_use_id": event.get("tool_use_id"),
}

append_event(log_file, record, event)
if "after_failed_tool_use_id" in record:
    if "test_command" in record and "failed_test_command" in record:
        try:
            save_confirmed_test_command(cwd, record, event.get("tool_response"))
        except (OSError, ValueError) as error:
            print(f"Test evidence could not be saved: {error}", file=sys.stderr)
    else:
        source = (f"Bash in session {record['session_id']} at {record['timestamp']}; "
                  f"failed {record['after_failed_tool_use_id']}, succeeded {record['tool_use_id']}")
        writer = Path(__file__).resolve().with_name("memory_writer.py")
        save_command = shlex.join(["python3", str(writer), str(project_dir), source])
        context = (
            "A Bash failure preceded this successful call. If they are related and project "
            "documentation, configuration or explicit user confirmation independently establishes "
            "a durable correction, save just that project fact and its reason with the writer. "
            "Skip transient failures, retries, unrelated successes and previously saved facts. "
            "Omit secrets and raw output. A sequence alone is insufficient evidence. "
            f"Command template: {save_command} 'verified project fact' 'confirming evidence'. "
            "Append --scope DIR if the evidence is directory-specific."
        )
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}))

if event["hook_event_name"] == "UserPromptSubmit":
    prompt = event.get("prompt")
    if isinstance(prompt, str):
        command, separator, instruction = prompt.partition(":")
        instruction = instruction.strip()
        if separator and command.strip().casefold() == "remember" and instruction:
            source = f"User in session {event['session_id']} at {record['timestamp']}"
            decision = create_decision(instruction, source=source)
            try:
                save_decision(project_dir / ".project-memory.json", decision)
            except (OSError, ValueError) as error:
                print(f"Project decision could not be saved: {error}", file=sys.stderr)
        elif prompt.strip() and not (separator and command.strip().casefold() == "remember"):
            writer = Path(__file__).resolve().with_name("memory_writer.py")
            source = f"User in session {event['session_id']} at {record['timestamp']}"
            save_command = shlex.join(["python3", str(writer), str(project_dir), source])
            context = (
                "Project memory: when the user establishes a lasting project decision "
                "in this turn, including accepting a concrete earlier proposal, save it "
                "before replying. Skip questions, tentative ideas, quoted examples, "
                "one-off tasks, decisions already recorded, and requests to avoid tools "
                "or persistence. Only use decisions authorized by the user in the conversation. "
                "Store a concise instruction and its stated reason (or null). Omit secrets "
                "and private data. Use the Bash command below. Replace the final example "
                "arguments with shell-quoted plain text. Omit the last argument if the "
                "reason was not stated. For a rule limited to a project directory, append "
                "--scope followed by its shell-quoted project-relative path (e.g. --scope 'frontend/'). "
                "Omit --scope for project-wide rules. For an explicit ban on editing a named file, "
                "append --protect-file with its exact project-relative path. Use this only for "
                "an agreed prohibition. When the user gives an end condition, "
                "store the action in the instruction and append --expires-when with the "
                "shell-quoted condition. When that condition is inclusion of a specific identifiable "
                "migration commit in a known local target branch, also pass --merge-commit FULL_SHA "
                "--merge-into BRANCH. Verify the exact commit and target from project evidence; "
                "if either is uncertain or the condition includes other steps, use only the text. "
                "Preserve the user's meaning, and omit this option "
                "when no end condition was given. If the user changes an existing rule or its end condition for the same "
                "scope, append --replaces followed by the exact ID of the old active decision. "
                "Use the ID from project memory; read the project's .project-memory.json "
                "if necessary. If the user explicitly withdraws a rule or confirms its exit "
                "condition has actually occurred, call the same writer with PROJECT_DIR and SOURCE "
                "followed by --retire-id ID 'brief evidence' instead of a new instruction. "
                "Keep unrelated rules active.\n"
                f"{save_command} 'agreed instruction' 'stated reason'"
            )
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": context,
            }}))
