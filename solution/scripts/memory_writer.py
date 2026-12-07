import sys
from pathlib import Path
from uuid import uuid4

from memory_io import locked_memory, write_memory
from merge_evidence import valid_merge_condition
from memory_schema import is_valid_decision, normalize_scope
from path_evidence import tracked_revision
from private_data import contains_private_data


def retire_decision(memory_file, decision_id, source, evidence):
    proof = {"source": source, "evidence": evidence}
    if not evidence.strip() or contains_private_data(proof, memory_file.parent):
        raise ValueError("Retirement requires non-sensitive evidence.")
    with locked_memory(memory_file) as memory:
        if not isinstance(memory, dict) or not isinstance(memory.get("decisions"), list):
            raise ValueError("Invalid project memory.")
        matches = [d for d in memory["decisions"] if is_valid_decision(d) and d["id"] == decision_id]
        if len(matches) != 1:
            raise ValueError("Retirement requires one known decision ID.")
        decision = matches[0]
        if decision["status"] == "active":
            decision.update(status="retired", retired_reason=evidence, retired_source=source)
            write_memory(memory_file, memory)


def create_decision(instruction, reason=None, source=None, scope=None, expires_when=None):
    decision = {
        "id": str(uuid4()),
        "instruction": instruction,
        "reason": reason,
        "source": source,
        "status": "active",
    }
    directory = normalize_scope(scope)
    if directory is not None:
        decision["scope"] = directory
    if expires_when is not None:
        decision["expires_when"] = expires_when
    return decision


def save_decision(memory_file: Path, decision, replaces=None):
    if not is_valid_decision(decision):
        raise ValueError("Invalid decision.")
    if contains_private_data(decision, memory_file.parent):
        raise ValueError("Decision contains private data and was not saved.")
    if replaces is not None and decision["status"] != "active":
        raise ValueError("A replacement decision must be active.")

    with locked_memory(memory_file) as memory:
        if not isinstance(memory, dict) or not isinstance(memory.get("decisions"), list):
            raise ValueError("Project memory must contain a decisions list.")
        decisions = memory["decisions"]
        valid = [item for item in decisions if is_valid_decision(item)]
        instruction = decision["instruction"].strip()
        scope = normalize_scope(decision.get("scope"))
        protected = decision.get("protect_file")
        if protected:
            path = (memory_file.parent / protected).resolve().relative_to(memory_file.parent.resolve())
            if scope and not path.is_relative_to(scope):
                raise ValueError("Protected file must be inside the decision scope.")
            if (memory_file.parent / path).is_dir():
                raise ValueError("Protection requires a file.")
            protected = decision["protect_file"] = path.as_posix()
        match = next((item for item in valid if item["status"] == "active"
                      and normalize_scope(item.get("scope")) == scope
                      and item["instruction"].strip() == instruction), None)
        if match and decision["status"] == "active" and any(
            match.get(key) != decision.get(key) for key in ("expires_when", "merge_condition", "protect_file")
        ):
            if replaces != match["id"]:
                raise ValueError("Changing enforcement or expiry requires --replaces with the active decision ID.")
            match = None

        if replaces is not None:
            targets = [item for item in valid if item["id"] == replaces]
            if len(targets) != 1:
                raise ValueError("Replacement requires one known decision ID.")
            previous = targets[0]
            if normalize_scope(previous.get("scope")) != scope:
                raise ValueError("A replacement must have the same scope as the old decision.")
            if previous["status"] == "retired":
                if match and previous.get("replaced_by") == match["id"]:
                    return
                raise ValueError("This decision is already retired.")
            if previous is match:
                return
            previous["status"] = "retired"
            previous["replaced_by"] = (match or decision)["id"]
        elif decision in decisions or (decision["status"] == "active" and match):
            return

        if decision["status"] != "active" or match is None:
            tracked_path = protected or scope
            if tracked_path:
                baseline = tracked_revision(memory_file.parent, tracked_path)
                if baseline:
                    decision["path_revision"] = baseline
            decisions.append(decision)

        write_memory(memory_file, memory)


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 5 and args[2] == "--retire-id":
        directory, source, _, decision_id, evidence = args
        try:
            retire_decision(Path(directory) / ".project-memory.json", decision_id, source, evidence)
        except (OSError, ValueError) as error:
            sys.exit(f"Project decision could not be retired: {error}")
        sys.exit(0)
    options = {}
    while len(args) >= 5 and args[-2] in ("--scope", "--protect-file", "--replaces", "--expires-when", "--merge-commit", "--merge-into"):
        option, value = args[-2:]
        if option in options:
            sys.exit(f"Duplicate option: {option}")
        options[option] = value
        args = args[:-2]
    if len(args) not in (3, 4):
        sys.exit("Usage: memory_writer.py PROJECT_DIR SOURCE INSTRUCTION [REASON] [--scope DIR] [--protect-file FILE] [--replaces ID] [--expires-when CONDITION [--merge-commit SHA --merge-into BRANCH]]")
    project_dir, source, instruction = args[:3]
    reason = args[3] if len(args) == 4 else None
    try:
        decision = create_decision(instruction, reason, source, scope=options.get("--scope"),
                                   expires_when=options.get("--expires-when"))
        if "--protect-file" in options:
            decision["protect_file"] = options["--protect-file"]
        if "--merge-commit" in options or "--merge-into" in options:
            condition = {"commit": options.get("--merge-commit"), "into": options.get("--merge-into")}
            if not decision.get("expires_when") or not valid_merge_condition(condition):
                raise ValueError("Merge expiry needs an end condition, a full commit hash and a local target branch.")
            decision["merge_condition"] = condition
        save_decision(Path(project_dir) / ".project-memory.json", decision, options.get("--replaces"))
    except (OSError, ValueError) as error:
        sys.exit(f"Project decision could not be saved: {error}")
