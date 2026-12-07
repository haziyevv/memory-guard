import os
import re
import subprocess


def valid_merge_condition(condition):
    if not isinstance(condition, dict):
        return False
    commit = condition.get("commit")
    branch = condition.get("into")
    return (isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) is not None
            and isinstance(branch, str) and bool(branch.strip()) and "\x00" not in branch)


def merged_target(project_dir, condition):
    """Return the exact target commit that contains the specified migration commit."""
    if not valid_merge_condition(condition):
        return None
    def git(*args):
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", str(project_dir), *args],
            capture_output=True, text=True, timeout=3,
            env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
        )

    try:
        target = git("show-ref", "--verify", "--hash", "refs/heads/" + condition["into"])
        if target.returncode:
            return None
        tip = target.stdout.strip()
        commit = condition["commit"]
        if git("cat-file", "-t", commit).stdout.strip() == "commit" and git("merge-base", "--is-ancestor", commit, tip).returncode == 0:
            return tip
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None
