"""Formatting Python code from notebook cells with Ruff's formatter (MIT, Black-compatible).

SQL is formatted in the browser (sql-formatter); Python needs a real parser, so cells are
sent here. Ruff runs as a short-lived process on the code alone: no files, no settings
from disk, a time limit, and a size limit.
"""

from __future__ import annotations

import subprocess

MAX_SOURCE = 200_000  # characters
TIMEOUT = 5  # seconds
LINE_LENGTH = 100


class FormatError(Exception):
    """The code could not be formatted; the message says why, for the person."""


def _ruff() -> str:
    from ruff.__main__ import find_ruff_bin

    return str(find_ruff_bin())


def format_python(source: str, ruff: str | None = None) -> str:
    if len(source) > MAX_SOURCE:
        raise FormatError("This cell is too long to format.")
    if not source.strip():
        return source
    try:
        done = subprocess.run(
            [ruff or _ruff(), "format", "--isolated", f"--line-length={LINE_LENGTH}",
             "--stdin-filename", "cell.py", "-"],
            input=source, capture_output=True, text=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FormatError("The Python formatter is not available right now.") from exc
    if done.returncode != 0:
        raise FormatError(_reason(done.stderr))
    formatted = done.stdout
    # A cell is not a file: keep it without the trailing newline that files get.
    return formatted.rstrip("\n") if not source.endswith("\n") else formatted


def _reason(stderr: str) -> str:
    """Ruff's parse error, without its file name, as one line."""
    for line in stderr.splitlines():
        line = line.strip()
        if "error:" in line.lower() or "failed to parse" in line.lower():
            text = line.split("cell.py:", 1)[-1].strip(" :")
            return f"The code has a syntax error, so it was not formatted: {text}"
    return "The code has a syntax error, so it was not formatted."
