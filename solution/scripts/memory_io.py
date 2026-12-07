import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def project_root(cwd):
    cwd = Path(cwd).resolve()
    for directory in (cwd, *cwd.parents):
        if (directory / ".project-memory.json").is_file() or (directory / ".git").exists():
            return directory
    return cwd


@contextmanager
def locked_memory(memory_file):
    # Serialize writers even when the memory file does not exist yet.
    directory_fd = os.open(memory_file.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        try:
            memory = json.loads(memory_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            memory = {"decisions": []}

        yield memory
    finally:
        os.close(directory_fd)


def write_memory(memory_file, memory):
    content = json.dumps(memory, ensure_ascii=False, indent=2) + "\n"
    with NamedTemporaryFile(dir=memory_file.parent, delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        temp_path.write_text(content, encoding="utf-8")
        temp_path.replace(memory_file)
    finally:
        temp_path.unlink(missing_ok=True)
