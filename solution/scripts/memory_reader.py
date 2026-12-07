import json
import sys
from pathlib import Path

from memory_io import locked_memory, write_memory
from memory_schema import is_valid_decision, normalize_scope
from merge_evidence import merged_target
from path_evidence import moved_path, tracked_revision


def active_decisions(project_dir):
    memory_file = project_dir / ".project-memory.json"
    with locked_memory(memory_file) as memory:
        if not isinstance(memory, dict):
            raise ValueError("Project memory must be a JSON object.")
        if not isinstance(memory.get("decisions"), list):
            raise ValueError("Project memory must contain a decisions list.")
        active = []
        changed = False
        for decision in memory["decisions"]:
            if not is_valid_decision(decision) or decision["status"] != "active":
                continue
            tracked = decision.get("protect_file") or normalize_scope(decision.get("scope"))
            if tracked and not decision.get("path_revision"):
                baseline = tracked_revision(project_dir, tracked)
                if baseline:
                    decision["path_revision"] = baseline
                    changed = True
            if tracked and moved_path(project_dir, tracked, decision.get("path_revision")):
                decision.update(status="retired", retired_reason="Git records a rename from the original path.")
                changed = True
                continue
            condition = decision.get("merge_condition")
            if condition and decision.get("expires_when"):
                target = merged_target(project_dir, condition)
                if target:
                    decision["status"] = "retired"
                    decision["retired_at_commit"] = target
                    changed = True
                    continue
            active.append(decision)
        if changed:
            try:
                write_memory(memory_file, memory)
            except OSError as error:
                print(f"Could not persist verified retirement: {error}", file=sys.stderr)
        return active


def send_context(project_dir, event_name, relative_directory, relative_file=None, tool_name=None):
    try:
        active = active_decisions(project_dir)
    except (OSError, ValueError) as error:
        print(f"Project memory could not be read or updated: {error}", file=sys.stderr)
        return
    selected = []
    for decision in active:
        protected = decision.get("protect_file")
        if protected:
            if relative_file != Path(protected):
                continue
            if tool_name in ("Edit", "Write"):
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": event_name, "permissionDecision": "deny",
                    "permissionDecisionReason": f"Project memory protects {protected}. {decision['instruction']}",
                }}))
                return
        scope = normalize_scope(decision.get("scope"))
        if scope is None or relative_directory.is_relative_to(Path(scope)):
            selected.append(decision)

    if selected:
        context = (
            "Project memory - active decisions. Apply a decision only when all its stated "
            "conditions match the current request. Preserve distinctions such as questions "
            "versus other messages. Apply relevant decisions quietly in ordinary replies; "
            "explain them when the user asks or when clarification is needed.\n"
            + json.dumps(selected, ensure_ascii=False)
        )
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": event_name, "additionalContext": context,
        }}))
