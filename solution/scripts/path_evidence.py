import os
import re
import subprocess
from pathlib import Path


def git(project, *args):
    try:
        run = subprocess.run(
            ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(project), *args],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3,
            env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout if run.returncode == 0 else None


def tracked_revision(project, relative_path):
    if not (project / relative_path).exists():
        return None
    revision = git(project, "rev-parse", "--verify", "HEAD")
    if revision:
        commit = revision.strip().decode("ascii")
        if git(project, "ls-tree", "-z", commit, "--", relative_path.rstrip("/")):
            return commit
    return None


def moved_path(project, relative_path, base):
    if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base):
        return False
    old = Path(relative_path)
    if (project / old).exists() or git(project, "merge-base", "--is-ancestor", base, "HEAD") is None:
        return False
    if git(project, "ls-tree", "-z", "HEAD", "--", old.as_posix()) != b"":
        return False
    changes = git(project, "diff", "--no-ext-diff", "--relative", "--name-status", "-z",
                  "--find-renames", "--diff-filter=R", base, "HEAD", "--", ".")
    if not changes:
        return False
    fields = changes.rstrip(b"\0").split(b"\0")
    for source in fields[1::3]:
        path = Path(os.fsdecode(source))
        if path == old or old in path.parents:
            return True
    return False
