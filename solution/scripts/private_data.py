import os
import re


_CREDENTIAL = re.compile(
    r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|"
    r"\b(?:sk-(?:ant-)?|gh[pousr]_|github_pat_|npm_|xox[baprs]-)[\w-]{12,}|"
    r"\bAKIA[A-Z0-9]{16}\b|\bBearer\s+[\w./+=~-]{8,}|"
    r"://[^/\s:@]+:[^/\s@]+@|"
    r"\b[\w.-]*(?:password|passwd|token|api[_-]?key|secret|credential)[\w.-]*"
    r"\s*(?:[:=]|\bis\b)\s*[\"']?[^\s\"']+|"
    r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+",
    re.IGNORECASE,
)


def contains_private_data(decision, project):
    text = "\n".join(str(value) for value in decision.values() if value is not None)
    if _CREDENTIAL.search(text):
        return True
    for key, value in os.environ.items():
        if value and re.search(r"(?:PASSWORD|PASSWD|TOKEN|API_KEY|SECRET|PRIVATE_KEY)$", key, re.I):
            if value in text:
                return True
    for path in project.glob(".env*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                name, sep, raw = line.strip().partition("=")
                if not sep or not re.fullmatch(r"(?:export\s+)?[A-Za-z_]\w*", name.strip()):
                    continue
                value = raw.strip()
                if value.startswith(('"', "'")):
                    value = value[1:].split(value[0], 1)[0]
                else:
                    value = value.partition(" #")[0].rstrip()
                if value and re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text):
                    return True
    return False
