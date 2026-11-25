"""Constrained, typed conditions for manifests (no expression evaluation).

A condition tests one value of a module's effective configuration:

    when: {path: config.lakehouse.enabled, equals: true}
    when: {path: mode, in: [selfHosted, job]}

`path` is either `mode` or a dotted path rooted at `config.`.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_PATH_RE = re.compile(r"^(mode|config(\.[A-Za-z_][A-Za-z0-9_]*)+)$")
_MISSING = object()


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    path: str
    equals: Any = None
    in_: list[Any] | None = Field(default=None, alias="in")

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        if not _PATH_RE.match(value):
            raise ValueError("path must be 'mode' or a dotted path starting with 'config.'")
        return value

    @model_validator(mode="after")
    def _one_operator(self) -> Condition:
        has_equals = "equals" in self.model_fields_set
        if has_equals == (self.in_ is not None):
            raise ValueError("a condition needs exactly one of 'equals' or 'in'")
        return self

    def evaluate(self, mode: str, config: dict[str, Any]) -> bool:
        value = mode if self.path == "mode" else lookup(config, self.path.split(".")[1:])
        if value is _MISSING:
            return False
        if self.in_ is not None:
            return value in self.in_
        return value == self.equals


def lookup(data: dict[str, Any], keys: list[str]) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return _MISSING
        current = current[key]
    return current
