"""Building blocks shared by source and destination types.

A connector type turns the user's input into a validated, non-secret `config` dict plus a
`secret` dict (stored encrypted), and can test a connection without writing anything.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import ValidationError


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"  # text | number | password | select | file | textarea
    required: bool = False
    default: Any = None
    help: str = ""
    placeholder: str = ""
    options: tuple[str, ...] = ()
    secret: bool = False
    accept: str = ""
    max_bytes: int | None = None
    encoding: str = "text"  # file fields: text (UTF-8) or base64 (binary files)
    # Show the field only while another field (`depends`) has one of these values.
    depends: str = ""
    when: tuple[str, ...] = ()
    paste: bool = False  # file fields: may also be pasted as text
    doc: str = ""  # a heading id in docs/guide that explains how to get this value


@dataclass(frozen=True)
class Check:
    id: str
    label: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest test class

    ok: bool
    checks: list[Check] = field(default_factory=list)

    @property
    def message(self) -> str:
        failed = next((c for c in self.checks if not c.ok), None)
        return failed.detail if failed else "All checks passed."

    def view(self) -> dict:
        return {"ok": self.ok, "message": self.message,
                "checks": [asdict(c) for c in self.checks]}


class ConfigError(ValueError):
    """Invalid user input, with messages per field."""

    def __init__(self, fields: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in fields.items()))
        self.fields = fields

    @classmethod
    def from_pydantic(cls, exc: ValidationError,
                      hints: dict[str, str] | None = None) -> ConfigError:
        """Per-field messages. `hints` replaces Pydantic's wording (regexes, types) per field."""
        fields: dict[str, str] = {}
        for error in exc.errors():
            name = str(error["loc"][0]) if error["loc"] else "_"
            if error["type"] == "extra_forbidden":
                text = "Unknown setting."
            elif error["type"] == "missing":
                text = "Required."
            elif hints and name in hints:
                text = hints[name]
            else:
                text = error["msg"].removeprefix("Value error, ")
            fields.setdefault(name, text)
        return cls(fields)


def clean(message: str, secrets: list[str]) -> str:
    """One line, secrets masked, bounded length: safe to show and to store."""
    text = " ".join(message.split())
    for value in secrets:
        if value:
            text = text.replace(value, "******")
    text = re.sub(r"password=\S+", "password=******", text)
    return text[:400]


def explain(raw_message: str, host: str, port: int, secrets: list[str]) -> str:
    """Turn a driver's connection error into a short hint, keeping the raw text after it."""
    raw = clean(raw_message, secrets)
    where = f"{host}:{port}"
    lowered = raw.lower()
    hints = [
        ("password authentication failed", "Wrong username or password."),
        ("access denied for user", "Wrong username or password."),
        ("could not translate host name", f"Host {host} was not found."),
        ("name or service not known", f"Host {host} was not found."),
        ("nodename nor servname", f"Host {host} was not found."),
        ("temporary failure in name resolution", f"Host {host} was not found."),
        ("connection refused", f"Nothing accepts connections on {where}."),
        ("timeout expired", f"Timed out reaching {where}. Check the host, port and firewall."),
        ("timed out", f"Timed out reaching {where}. Check the host, port and firewall."),
        ("no pg_hba.conf entry", "The server does not allow this connection (pg_hba.conf)."),
        ("unknown database", "That database does not exist."),
        ("does not exist", ""),
        ("ssl", ""),
    ]
    for needle, hint in hints:
        if needle in lowered:
            return f"{hint} ({raw})" if hint else raw
    return raw
