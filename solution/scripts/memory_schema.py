from pathlib import PurePosixPath


def normalize_scope(scope):
    if scope is None:
        return None
    if not isinstance(scope, str) or not scope.strip() or "\x00" in scope:
        raise ValueError("Scope must be a project-relative directory.")
    path = PurePosixPath(scope.strip())
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Scope must stay inside the project.")
    return f"{path}/" if path.parts else None


def is_valid_decision(decision):
    if not isinstance(decision, dict):
        return False

    for field in ("id", "instruction"):
        value = decision.get(field)
        if not isinstance(value, str) or not value.strip():
            return False

    for field in ("reason", "source"):
        value = decision.get(field)
        if value is not None and not isinstance(value, str):
            return False

    condition = decision.get("expires_when")
    if condition is not None and (not isinstance(condition, str) or not condition.strip()):
        return False

    protected = decision.get("protect_file")
    if protected is not None:
        if not isinstance(protected, str) or not protected.strip() or "\x00" in protected:
            return False
        path = PurePosixPath(protected)
        if not path.parts or path.is_absolute() or ".." in path.parts or protected.endswith("/"):
            return False

    try:
        normalize_scope(decision.get("scope"))
    except ValueError:
        return False
    return decision.get("status") in ("active", "retired")
