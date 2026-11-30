"""End-to-end: the PipeCrate image builds, migrates, creates the admin, and signs in.

Run with: uv run pytest -m integration -k install
(needs Docker and network access: the first build downloads Python and npm packages)
"""

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path)
    yield stack
    stack.destroy()


def login(base: str, password: str) -> httpx.Client:
    client = httpx.Client(base_url=base, headers=HEADERS, timeout=10)
    response = client.post("/api/auth/login", json={"username": "admin", "password": password})
    assert response.status_code == 200, response.text
    return client


def test_install_signs_in_and_keeps_users_across_restarts(stack):
    stack.up()
    base = stack.url
    assert stack.health() == {service: "healthy" for service in (
        "postgres", "seaweedfs", "lakekeeper", "trino", "notebooks", "pipecrate")}

    health = httpx.get(f"{base}/api/health").json()
    assert health["status"] == "ok" and health["database"] is True
    page = httpx.get(f"{base}/connections")
    assert '<div id="root">' in page.text and page.headers["x-frame-options"] == "DENY"
    assert httpx.get(f"{base}/api/auth/me").status_code == 401

    password = stack.env["PIPECRATE_ADMIN_PASSWORD"]
    wrong = httpx.post(f"{base}/api/auth/login", headers=HEADERS,
                       json={"username": "admin", "password": "not-the-password"})
    assert wrong.status_code == 401
    client = login(base, password)
    assert client.get("/api/auth/me").json()["username"] == "admin"
    changed = client.post("/api/auth/password",
                          json={"current": password, "new": "integration-pass-1"})
    assert changed.status_code == 200, changed.text

    logs = stack.logs("pipecrate")
    assert "created admin user 'admin'" in logs and password not in logs

    # Restart: users live in Postgres, and the env password does not recreate the admin.
    stack.stop()
    stack.up()
    assert login(base, "integration-pass-1").get("/api/auth/me").status_code == 200
    stale = httpx.post(f"{base}/api/auth/login", headers=HEADERS,
                       json={"username": "admin", "password": password})
    assert stale.status_code == 401


def test_destinations_against_a_real_postgres(stack):
    stack.up()
    env = stack.env
    client = login(stack.url, env["PIPECRATE_ADMIN_PASSWORD"])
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
        "secret": {"password": env["POSTGRES_PASSWORD"]}})
    assert manual.json()["test"]["ok"] is True, manual.text
    assert env["POSTGRES_PASSWORD"] not in manual.text

    wrong = client.post("/api/destinations/test", json={
        "type": "postgres", "config": server, "secret": {"password": "wrong-password"}}).json()
    assert wrong["ok"] is False and wrong["message"].startswith("Wrong username or password.")

    # A role that may connect but not create anything fails the permission check.
    stack.psql("CREATE ROLE reader LOGIN PASSWORD 'reader-pass-123'")
    reader = client.post("/api/destinations/test", json={
        "type": "postgres", "config": {**server, "username": "reader"},
        "secret": {"password": "reader-pass-123"}}).json()
    assert reader["ok"] is False
    assert reader["checks"][0]["ok"] is True
    assert "cannot create it" in reader["checks"][1]["detail"]

    # The Lakehouse destination is created on first start; the others were tested on save.
    listed = client.get("/api/destinations").json()
    assert [d["name"] for d in listed] == ["Lakehouse", "Manual", "Platform warehouse"]
    assert all(d["lastTest"]["ok"] for d in listed[1:])
