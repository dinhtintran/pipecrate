"""Keep a generated project's `.env` in step with `.env.example`.

Python twin of `scripts/init-env.sh`. A missing `.env` is created from `.env.example` with
random values for `__GENERATE__` placeholders. In an existing `.env`, variables added by
new modules are appended and existing values are never changed. The file is mode 600.
"""

from __future__ import annotations

import os
import re
import secrets
import string
from pathlib import Path

GENERATE = "__GENERATE__"
_ASSIGNMENT = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
_ALPHABET = string.ascii_letters + string.digits


def random_value(length: int = 32) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def _filled(line: str) -> str:
    match = _ASSIGNMENT.match(line)
    if match and match.group(2) == GENERATE:
        return f"{match.group(1)}={random_value()}"
    return line


def sync_env(project_dir: Path) -> list[str]:
    """Create or complete `.env`. Returns the variable names that were added."""
    example = project_dir / ".env.example"
    env = project_dir / ".env"
    if not example.is_file():
        return []
    lines = example.read_text(encoding="utf-8").splitlines()
    wanted = [m.group(1) for m in map(_ASSIGNMENT.match, lines) if m]

    if not env.exists():
        _write_private(env, "\n".join(_filled(line) for line in lines) + "\n")
        return wanted

    current = env.read_text(encoding="utf-8")
    present = {m.group(1) for m in map(_ASSIGNMENT.match, current.splitlines()) if m}
    missing = [line for line in lines
               if (m := _ASSIGNMENT.match(line)) and m.group(1) not in present]
    if not missing:
        return []
    addition = "# Added by PipeCrate for new modules\n" + "\n".join(map(_filled, missing))
    separator = "" if current.endswith("\n") or not current else "\n"
    _write_private(env, f"{current}{separator}\n{addition}\n")
    return [_ASSIGNMENT.match(line).group(1) for line in missing]


def _write_private(path: Path, content: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
