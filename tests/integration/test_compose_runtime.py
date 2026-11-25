"""End-to-end: the PipeCrate app builds, migrates, creates the admin, and signs in.

Run with: uv run pytest -m integration -k runtime
(needs Docker and network access: the first build downloads Python and npm packages)
"""

import socket
import subprocess
import uuid

import httpx
import pytest
import yaml

from pipecrate.service import ProjectService

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env_values(project_dir) -> dict[str, str]:
    lines = (project_dir / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


@pytest.fixture
def runtime_project(tmp_path, shipped_registry):
    service = ProjectService(shipped_registry)
    app_port, pg_port = free_port(), free_port()
    service.init(tmp_path, f"pc-it-{uuid.uuid4().hex[:8]}", ["pipecrate-runtime"])
    spec_file = tmp_path / "pipecrate.yaml"
    spec = yaml.safe_load(spec_file.read_text())
    spec["spec"]["modules"]["pipecrate-runtime"]["config"] = {"ports": {"app": app_port}}
    spec["spec"]["modules"]["postgres"] = {"enabled": True,
                                           "config": {"ports": {"postgres": pg_port},
                                                      "databases": ["analytics"]}}
    spec_file.write_text(yaml.safe_dump(spec))
    service.generate(tmp_path)
    adapter = service.runtime(tmp_path)
    yield service, tmp_path, adapter, f"http://127.0.0.1:{app_port}"
    subprocess.run(adapter.base_command() + ["down", "--volumes", "--rmi", "local"],
                   cwd=tmp_path, capture_output=True)


def login(base: str, password: str) -> httpx.Client:
    client = httpx.Client(base_url=base, headers=HEADERS, timeout=10)
    response = client.post("/api/auth/login", json={"username": "admin", "password": password})
    assert response.status_code == 200, response.text
    return client


def test_runtime_signs_in_and_keeps_users_across_restarts(runtime_project):
    service, project_dir, adapter, base = runtime_project
    # No .env yet: `up` creates it, including the app's generated secrets.
    added = service.up(project_dir)
    assert {"PIPECRATE_ADMIN_PASSWORD", "PIPECRATE_SECRET_KEY", "POSTGRES_ADMIN_PASSWORD"} \
        <= set(added)
    assert {s.service: s.health for s in adapter.status()} == {
        "postgres": "healthy", "pipecrate-runtime": "healthy"}

    health = httpx.get(f"{base}/api/health").json()
    assert health["status"] == "ok" and health["database"] is True
    page = httpx.get(f"{base}/connections")
    assert '<div id="root">' in page.text and page.headers["x-frame-options"] == "DENY"
    assert httpx.get(f"{base}/api/auth/me").status_code == 401

    password = env_values(project_dir)["PIPECRATE_ADMIN_PASSWORD"]
    wrong = httpx.post(f"{base}/api/auth/login", headers=HEADERS,
                       json={"username": "admin", "password": "not-the-password"})
    assert wrong.status_code == 401
    client = login(base, password)
    assert client.get("/api/auth/me").json()["username"] == "admin"
    changed = client.post("/api/auth/password",
                          json={"current": password, "new": "integration-pass-1"})
    assert changed.status_code == 200, changed.text

    logs = adapter.logs("pipecrate-runtime", tail=2000)
    assert "created admin user 'admin'" in logs and password not in logs

    # Restart: users live in Postgres, and the env password does not recreate the admin.
    adapter.down()
    assert service.up(project_dir) == []
    assert login(base, "integration-pass-1").get("/api/auth/me").status_code == 200
    stale = httpx.post(f"{base}/api/auth/login", headers=HEADERS,
                       json={"username": "admin", "password": password})
    assert stale.status_code == 401


def psql(adapter, project_dir, sql: str, password: str):
    argv = adapter.base_command() + [
        "exec", "-T", "-e", f"PGPASSWORD={password}", "postgres", "psql", "-h", "127.0.0.1",
        "-U", "pipecrate", "-d", "analytics", "-v", "ON_ERROR_STOP=1", "-tAc", sql]
    result = subprocess.run(argv, cwd=project_dir, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_destinations_against_a_real_postgres(runtime_project):
    service, project_dir, adapter, base = runtime_project
    service.up(project_dir)
    env = env_values(project_dir)
    client = login(base, env["PIPECRATE_ADMIN_PASSWORD"])
    assert client.get("/api/destination-types").json()["platform"] == {"databases": ["analytics"]}

    platform = client.post("/api/destinations", json={
        "name": "Platform warehouse", "type": "postgres",
        "config": {"platform": True, "database": "analytics"}})
    assert platform.status_code == 201, platform.text
    checks = {c["id"]: c for c in platform.json()["test"]["checks"]}
    assert checks["connect"]["ok"] and checks["connect"]["detail"].startswith(
        "Connected to PostgreSQL 18")
    assert checks["schema"]["ok"] and "will be created" in checks["schema"]["detail"]

    server = {"host": "postgres", "port": 5432, "database": "analytics", "username": "pipecrate",
              "schema": "raw", "sslmode": "disable"}
    manual = client.post("/api/destinations", json={
        "name": "Manual", "type": "postgres", "config": server,
        "secret": {"password": env["POSTGRES_ADMIN_PASSWORD"]}})
    assert manual.json()["test"]["ok"] is True, manual.text
    assert env["POSTGRES_ADMIN_PASSWORD"] not in manual.text

    wrong = client.post("/api/destinations/test", json={
        "type": "postgres", "config": server, "secret": {"password": "wrong-password"}}).json()
    assert wrong["ok"] is False and wrong["message"].startswith("Wrong username or password.")

    # A role that may connect but not create anything fails the permission check.
    psql(adapter, project_dir, "CREATE ROLE reader LOGIN PASSWORD 'reader-pass-123'",
         env["POSTGRES_ADMIN_PASSWORD"])
    reader = client.post("/api/destinations/test", json={
        "type": "postgres", "config": {**server, "username": "reader"},
        "secret": {"password": "reader-pass-123"}}).json()
    assert reader["ok"] is False
    assert reader["checks"][0]["ok"] is True
    assert "cannot create it" in reader["checks"][1]["detail"]

    listed = client.get("/api/destinations").json()
    assert [d["name"] for d in listed] == ["Manual", "Platform warehouse"]
    assert all(d["lastTest"]["ok"] for d in listed)
