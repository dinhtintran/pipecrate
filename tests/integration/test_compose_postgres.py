"""End-to-end: PostgreSQL with a generated password, databases created on start.

Run with: uv run pytest -m integration   (needs Docker; pulls postgres:18.6-alpine)
"""

import socket
import subprocess
import uuid

import pytest

from pipecrate.service import ProjectService

pytestmark = pytest.mark.integration


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env_values(project_dir) -> dict[str, str]:
    lines = (project_dir / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def set_config(project_dir, port: int, databases: list[str]) -> None:
    spec = project_dir / "pipecrate.yaml"
    head = spec.read_text().split("      enabled: true\n", 1)[0]
    spec.write_text(head + "      enabled: true\n      config:\n        ports:\n"
                    f"          postgres: {port}\n        databases: [{', '.join(databases)}]\n")


@pytest.fixture
def pg_project(tmp_path, shipped_registry):
    service = ProjectService(shipped_registry)
    port = free_port()
    service.init(tmp_path, f"pc-it-{uuid.uuid4().hex[:8]}", ["postgres"])
    set_config(tmp_path, port, ["analytics", "app_meta"])
    service.generate(tmp_path)
    subprocess.run(["./scripts/init-env.sh"], cwd=tmp_path, check=True, capture_output=True)
    adapter = service.runtime(tmp_path)
    yield service, tmp_path, adapter, port
    adapter.down(remove_volumes=True)


def psql(adapter, project_dir, sql: str, password: str, db: str = "postgres"):
    argv = adapter.base_command() + [
        "exec", "-T", "-e", f"PGPASSWORD={password}", "postgres",
        "psql", "-h", "postgres", "-U", "pipecrate", "-d", db, "-v", "ON_ERROR_STOP=1",
        "-tAc", sql]
    return subprocess.run(argv, cwd=project_dir, capture_output=True, text=True)


def databases(adapter, project_dir, password: str) -> set[str]:
    out = psql(adapter, project_dir,
               "SELECT datname FROM pg_database WHERE NOT datistemplate", password)
    assert out.returncode == 0, out.stderr
    return set(out.stdout.split())


def test_postgres_databases_auth_and_persistence(pg_project):
    service, project_dir, adapter, port = pg_project
    adapter.validate()
    adapter.up()

    # `up` waits for health, and health requires the databases.
    assert {s.service: s.health for s in adapter.status()} == {"postgres": "healthy"}
    password = env_values(project_dir)["POSTGRES_ADMIN_PASSWORD"]
    assert databases(adapter, project_dir, password) == {"postgres", "analytics", "app_meta"}
    with socket.create_connection(("127.0.0.1", port), timeout=5):
        pass  # published on loopback at the configured port

    # Connections over the compose network (how other services connect) need the password.
    denied = psql(adapter, project_dir, "SELECT 1", "wrong-password")
    assert denied.returncode != 0 and "password authentication failed" in denied.stderr
    assert password not in adapter.logs("postgres", tail=2000)

    write = psql(adapter, project_dir,
                 "CREATE TABLE runs (id int); INSERT INTO runs VALUES (42)", password, "analytics")
    assert write.returncode == 0, write.stderr

    # Changing the list adds databases; removed names and existing data are kept.
    set_config(project_dir, port, ["warehouse_meta"])
    service.generate(project_dir)
    adapter.up()
    assert databases(adapter, project_dir, password) == {
        "postgres", "analytics", "app_meta", "warehouse_meta"}

    adapter.down()
    adapter.up()
    read = psql(adapter, project_dir, "SELECT id FROM runs", password, "analytics")
    assert read.stdout.strip() == "42"
