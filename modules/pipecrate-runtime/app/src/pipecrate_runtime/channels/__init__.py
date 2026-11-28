"""Notification channel types: where PipeCrate sends a message when a connection fails.

A channel type is shaped like a source or destination type (form fields, parse, test,
target, secrets), so it reuses the same routes and editor. Its `test` checks the settings
without posting anything; `send` delivers a message and raises DeliveryError on failure.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

from pipecrate_runtime.connectors import ConfigError, Field, TestResult
from pipecrate_runtime.settings import Settings

__all__ = ["ChannelType", "DeliveryError", "Message", "catalog", "registry"]
TIMEOUT = 10


@dataclass(frozen=True)
class Message:
    subject: str
    text: str  # plain text, several lines
    url: str | None = None
    ok: bool = False  # True for "works again" and test messages


class DeliveryError(RuntimeError):
    pass


class ChannelType(Protocol):
    id: str
    title: str
    description: str
    fields: tuple[Field, ...]

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]: ...

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult: ...

    def target(self, config: dict) -> str: ...

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]: ...

    def send(self, config: dict, secret: dict | None, message: Message) -> None: ...


def registry() -> dict[str, ChannelType]:
    from pipecrate_runtime.channels.email import EmailChannel
    from pipecrate_runtime.channels.slack import SlackChannel
    from pipecrate_runtime.channels.telegram import TelegramChannel

    return {t.id: t for t in (EmailChannel(), SlackChannel(), TelegramChannel())}


def catalog(settings: Settings) -> dict:
    return {"types": [{"id": t.id, "title": t.title, "description": t.description,
                       "available": True, "fields": [asdict(f) for f in t.fields]}
                      for t in registry().values()]}


# -- helpers for the channel types ----------------------------------------------------

def validate(model: type[BaseModel], data: dict, hints: dict[str, str]) -> dict:
    try:
        return model.model_validate(data).model_dump()
    except ValidationError as exc:
        raise ConfigError.from_pydantic(exc, hints) from exc


def merged_secret(secret: dict | None, stored: dict | None) -> dict:
    """Blank form values keep what is stored (secrets are never sent back to the browser)."""
    given = {k: v for k, v in (secret or {}).items() if v not in (None, "")}
    return {**(stored or {}), **given}


def post_json(url: str, payload: dict) -> tuple[int, str]:
    """POST JSON; returns (status, body) for any HTTP answer. Network errors raise OSError."""
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "PipeCrate"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            return response.status, response.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(4096).decode("utf-8", "replace")
