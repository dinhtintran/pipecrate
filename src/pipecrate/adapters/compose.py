"""Docker Compose deployment adapter.

Operates on a *generated* project (it reads pipecrate.lock.yaml, not the spec), so what
it starts is exactly what was generated. Commands are built as argv lists from validated
module/service names; no shell strings are ever executed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from pipecrate.adapters.base import ServiceStatus
from pipecrate.errors import RuntimeAdapterError
from pipecrate.generator import COMPOSE_FILE
from pipecrate.lockfile import Lock, load_lock

OVERRIDE_FILE = "deploy/compose/compose.override.yaml"
Runner = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]


def _default_runner(argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, check=False)


class ComposeAdapter:
    def __init__(self, project_dir: Path, lock: Lock, runner: Runner = _default_runner):
        self.project_dir = project_dir
        self.lock = lock
        self._run = runner

    @classmethod
    def for_project(cls, project_dir: Path, runner: Runner = _default_runner) -> ComposeAdapter:
        lock = load_lock(project_dir)
        if lock is None or not (project_dir / COMPOSE_FILE).is_file():
            raise RuntimeAdapterError(f"{project_dir} has not been generated yet; run "
                                      "`pipecrate generate` first")
        if lock.target != "compose":
            raise RuntimeAdapterError(f"project target is {lock.target!r}, not compose")
        return cls(project_dir, lock, runner)

    # -- command construction -------------------------------------------------------

    def base_command(self) -> list[str]:
        argv = ["docker", "compose", "--project-name", self.lock.composeProjectName,
                "--project-directory", "deploy/compose", "-f", COMPOSE_FILE]
        if (self.project_dir / OVERRIDE_FILE).is_file():
            argv += ["-f", OVERRIDE_FILE]
        if (self.project_dir / ".env").is_file():
            argv += ["--env-file", ".env"]
        return argv

    def services_for(self, modules: list[str] | None) -> list[str]:
        if not modules:
            return []
        services: list[str] = []
        for module in modules:
            locked = self.lock.modules.get(module)
            if locked is None:
                raise RuntimeAdapterError(f"module {module!r} is not part of this project",)
            if not locked.services:
                raise RuntimeAdapterError(f"module {module!r} is {locked.runtimeKind}; it has no "
                                          "services to operate")
            services.extend(locked.services)
        return services

    # -- operations -----------------------------------------------------------------

    def validate(self) -> None:
        self._compose(["config", "--quiet"])

    def up(self, modules: list[str] | None = None, wait: bool = True) -> None:
        self._require_env()
        args = ["up", "--detach", "--remove-orphans"] if not modules else ["up", "--detach"]
        if wait:
            args += ["--wait"]
        self._compose(args + self.services_for(modules))

    def down(self, remove_volumes: bool = False) -> None:
        self._compose(["down", "--remove-orphans"] + (["--volumes"] if remove_volumes else []))

    def status(self) -> list[ServiceStatus]:
        # Without .env, Compose cannot even interpolate the file (required secrets), and
        # nothing can have been started from it, so every service is simply not created.
        if self._env_missing():
            observed = {}
        else:
            out = self._compose(["ps", "--all", "--format", "json"]).stdout
            observed = {row["Service"]: row for row in _parse_ps(out)}
        statuses = []
        for module in self.lock.order:
            for service in self.lock.modules[module].services:
                row = observed.get(service)
                if row is None:
                    statuses.append(ServiceStatus(module, service, "not-created", ""))
                    continue
                statuses.append(ServiceStatus(
                    module, service, row.get("State", ""), row.get("Health", ""),
                    row.get("Publishers") and _format_ports(row["Publishers"]) or "",
                    row.get("ExitCode"),
                ))
        return statuses

    def logs(self, module: str, tail: int = 200) -> str:
        if tail < 1 or tail > 10_000:
            raise RuntimeAdapterError("tail must be between 1 and 10000")
        out = self._compose(["logs", "--no-color", "--tail", str(tail)]
                            + self.services_for([module])).stdout
        return self.redact(out)

    # -- helpers --------------------------------------------------------------------

    def redact(self, text: str) -> str:
        for value in self._secret_values():
            text = text.replace(value, "******")
        return text

    def _secret_values(self) -> list[str]:
        env = self.project_dir / ".env"
        if not env.is_file():
            return []
        values = []
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                value = line.split("=", 1)[1].strip().strip("'\"")
                if len(value) >= 4:
                    values.append(value)
        return sorted(values, key=len, reverse=True)

    def _env_missing(self) -> bool:
        example = self.project_dir / ".env.example"
        needs_env = example.is_file() and any(
            line.strip() and not line.startswith("#")
            for line in example.read_text(encoding="utf-8").splitlines())
        return needs_env and not (self.project_dir / ".env").is_file()

    def _require_env(self) -> None:
        if self._env_missing():
            raise RuntimeAdapterError("missing .env; create it with ./scripts/init-env.sh "
                                      "(generates local dev credentials)")

    def _compose(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        if shutil.which("docker") is None:
            raise RuntimeAdapterError("docker CLI not found; install Docker Engine with the "
                                      "Compose plugin")
        result = self._run(self.base_command() + args, self.project_dir)
        if result.returncode != 0:
            detail = self.redact((result.stderr or result.stdout or "").strip())
            raise RuntimeAdapterError(f"docker compose {args[0]} failed:\n{detail}")
        return result


def _parse_ps(output: str) -> list[dict]:
    output = output.strip()
    if not output:
        return []
    if output.startswith("["):  # older Compose versions print a JSON array
        return json.loads(output)
    return [json.loads(line) for line in output.splitlines() if line.strip()]


def _format_ports(publishers: list[dict]) -> str:
    seen = []
    for p in publishers:
        if p.get("PublishedPort"):
            entry = f"{p.get('URL', '')}:{p['PublishedPort']}->{p.get('TargetPort')}"
            if entry not in seen:
                seen.append(entry)
    return ", ".join(seen)
