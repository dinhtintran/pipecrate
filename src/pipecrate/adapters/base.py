"""Deployment adapter interface. Compose implements it now; Helm/Kubernetes later."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ServiceStatus:
    module: str
    service: str
    state: str  # running | exited | created | restarting | not-created | ...
    health: str  # healthy | unhealthy | starting | "" when no healthcheck
    ports: str = ""
    exit_code: int | None = None


class DeploymentAdapter(Protocol):
    def validate(self) -> None: ...

    def up(self, modules: list[str] | None = None, wait: bool = True) -> None: ...

    def down(self, remove_volumes: bool = False) -> None: ...

    def status(self) -> list[ServiceStatus]: ...

    def logs(self, module: str, tail: int = 200) -> str: ...
