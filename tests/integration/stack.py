"""Runs deploy/compose.yaml as an isolated Compose project for integration tests."""

from __future__ import annotations

import json
import secrets
import socket
import subprocess
import uuid
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Stack:
    """One PipeCrate install with its own project name, ports, passwords and volumes."""

    def __init__(self, workdir: Path, extra_compose: str | None = None):
        self.workdir = workdir
        self.project = f"pc-it-{uuid.uuid4().hex[:8]}"
        self.app_port, self.pg_port = free_port(), free_port()
        self.env = {"POSTGRES_PASSWORD": secrets.token_hex(16),
                    "PIPECRATE_ADMIN_PASSWORD": secrets.token_hex(16),
                    "PIPECRATE_SECRET_KEY": secrets.token_hex(24),
                    "S3_ACCESS_KEY": secrets.token_hex(10),
                    "S3_SECRET_KEY": secrets.token_hex(20),
                    "LAKEKEEPER_ENCRYPTION_KEY": secrets.token_hex(24),
                    "NOTEBOOK_TOKEN": secrets.token_hex(24),
                    "PIPECRATE_PORT": str(self.app_port), "POSTGRES_PORT": str(self.pg_port)}
        env_file = workdir / ".env"
        env_file.write_text("".join(f"{k}={v}\n" for k, v in self.env.items()))
        self.command = ["docker", "compose", "-p", self.project, "--env-file", str(env_file),
                        "-f", str(DEPLOY / "compose.yaml")]
        if extra_compose:
            override = workdir / "compose.override.yaml"
            override.write_text(extra_compose)
            self.command += ["-f", str(override)]
        self.url = f"http://127.0.0.1:{self.app_port}"

    def compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        result = subprocess.run([*self.command, *args], capture_output=True, text=True)
        if check and result.returncode != 0:
            raise AssertionError(f"docker compose {' '.join(args)} failed:\n{result.stderr}")
        return result

    def up(self) -> None:
        self.compose("up", "-d", "--build", "--wait")

    def stop(self) -> None:
        self.compose("down")

    def destroy(self) -> None:
        self.compose("down", "--volumes", check=False)

    def health(self) -> dict[str, str]:
        lines = self.compose("ps", "--format", "json").stdout.splitlines()
        rows = [json.loads(line) for line in lines if line.strip()]
        return {r["Service"]: r.get("Health") or r["State"] for r in rows}

    def logs(self, service: str) -> str:
        return self.compose("logs", "--no-color", "--tail", "2000", service).stdout

    def trino(self, sql: str) -> str:
        """Run a statement as the platform's own Trino user and return the CSV output."""
        result = self.compose("exec", "-T", "trino", "trino", "--user", "pipecrate",
                              "--output-format", "CSV_UNQUOTED", "--execute", sql)
        return result.stdout.strip()

    def psql(self, statement: str, db: str = "analytics") -> str:
        result = self.compose("exec", "-T", "-e", f"PGPASSWORD={self.env['POSTGRES_PASSWORD']}",
                              "postgres", "psql", "-h", "127.0.0.1", "-U", "pipecrate", "-d", db,
                              "-v", "ON_ERROR_STOP=1", "-tAc", statement)
        return result.stdout.strip()
