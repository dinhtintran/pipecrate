"""Destinations: validation, write-only secrets, platform PostgreSQL, connection tests."""

from __future__ import annotations

import socket
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pipecrate import auth
from pipecrate.app import create_app
from pipecrate.db import Database, Destination
from pipecrate.destinations import Check, TestResult
from pipecrate.destinations.postgres import PostgresDestination
from pipecrate.settings import Settings

HEADERS = {"X-PipeCrate-Client": "test"}
PASSWORD = "correct-horse-battery"
SERVER = {"host": "db.example.com", "port": 5432, "database": "analytics",
          "username": "loader", "schema": "raw", "sslmode": "require"}


@pytest.fixture
def tested(monkeypatch):
    """Record connection tests instead of opening real connections."""
    calls = []

    def fake_test(self, config, secret, settings):
        calls.append((config, secret))
        ok = (secret or {}).get("password") != "bad" and config["database"] != "down"
        return TestResult(ok, [Check("connect", "Connect and sign in", ok,
                                     "Connected." if ok else "Wrong username or password.")])

    monkeypatch.setattr(PostgresDestination, "test", fake_test)
    return calls


def make_client(tmp_path, platform: bool = True) -> tuple[TestClient, Database]:
    env = {"RUNTIME_DATABASE_URL": f"sqlite:///{tmp_path / 'runtime.db'}",
           "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_ADMIN_PASSWORD": PASSWORD}
    if platform:
        env |= {"RUNTIME_DB_HOST": "postgres", "RUNTIME_DB_USER": "pipecrate",
                "RUNTIME_DB_PASSWORD": "platform-secret", "RUNTIME_PLATFORM_DATABASES": "analytics"}
    settings = Settings.from_env(env)
    database = Database(settings.database_url)
    database.migrate()
    with database.session() as session:
        auth.ensure_admin(session, settings)
    client = TestClient(create_app(settings, database), headers=HEADERS)
    assert client.post("/api/auth/login", json={"username": "admin",
                                                "password": PASSWORD}).status_code == 200
    return client, database


@pytest.fixture
def client(tmp_path, tested):
    return make_client(tmp_path)[0]


def create(client, **overrides):
    body = {"name": "Warehouse", "type": "postgres", "config": dict(SERVER),
            "secret": {"password": "db-secret"}} | overrides
    return client.post("/api/destinations", json=body)


def test_catalog_lists_available_upcoming_types_and_platform(client):
    data = client.get("/api/destination-types").json()
    types = {t["id"]: t for t in data["types"]}
    assert types["postgres"]["available"] is True
    assert types["bigquery"]["available"] is True
    assert types["s3"]["available"] is True
    assert types["clickhouse"]["available"] is True and types["mysql"]["available"] is True
    assert types["sqlserver"]["available"] is True
    assert all(types[t]["available"] for t in ("gcs", "adls", "fabric"))
    password = next(f for f in types["postgres"]["fields"] if f["name"] == "password")
    assert password["secret"] is True and password["kind"] == "password"
    assert data["platform"] == {"databases": ["analytics"]}


def test_create_tests_and_never_returns_the_password(client, tmp_path):
    response = create(client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["test"]["ok"] is True and body["lastTest"]["ok"] is True
    assert body["hasSecret"] is True and "db-secret" not in response.text
    assert body["target"] == "db.example.com:5432 · analytics · schema raw"
    assert "db-secret" not in client.get("/api/destinations").text


def test_secret_is_encrypted_at_rest(tmp_path, tested):
    client, database = make_client(tmp_path)
    create(client)
    with database.session() as session:
        row = session.scalar(select(Destination))
    assert "db-secret" not in row.secret and "password" not in row.config


def test_failing_test_still_saves_and_is_recorded(client):
    body = create(client, secret={"password": "bad"}).json()
    assert body["test"]["ok"] is False
    assert body["lastTest"] == {"at": body["lastTest"]["at"], "ok": False,
                                "message": "Wrong username or password."}


def test_validation_errors_are_reported_per_field(client):
    bad = create(client, config={**SERVER, "host": "", "port": 70000, "schema": "Raw Data"},
                 secret=None)
    assert bad.status_code == 422
    fields = bad.json()["detail"]["fields"]
    assert {"port", "schema"} <= set(fields)
    missing = create(client, config={k: v for k, v in SERVER.items() if k != "username"})
    assert missing.json()["detail"]["fields"] == {"username": "Required."}
    no_password = create(client, secret=None)
    assert no_password.json()["detail"]["fields"] == {"password": "Required."}
    extra = create(client, config={**SERVER, "options": "-c evil"})
    assert extra.status_code == 422
    unknown = create(client, type="clickhouse")
    assert unknown.status_code == 422


def test_names_are_unique_case_insensitively(client):
    assert create(client).status_code == 201
    clash = create(client, name="  warehouse ")
    assert clash.status_code == 409
    assert clash.json()["detail"]["fields"] == {"name": "Already used."}


def test_update_keeps_the_password_when_left_blank(client, tested):
    created = create(client).json()
    body = {"name": "Renamed", "type": "postgres",
            "config": {**SERVER, "schema": "landing"}, "secret": {"password": ""}}
    updated = client.put(f"/api/destinations/{created['id']}", json=body)
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Renamed"
    assert tested[-1][1] == {"password": "db-secret"}  # stored password reused
    client.put(f"/api/destinations/{created['id']}",
               json=body | {"secret": {"password": "rotated"}})
    assert tested[-1][1] == {"password": "rotated"}
    other = create(client, name="Other").json()
    clash = client.put(f"/api/destinations/{other['id']}", json=body)
    assert clash.status_code == 409
    retype = client.put(f"/api/destinations/{other['id']}", json=body | {"type": "bigquery"})
    assert retype.status_code == 422


def test_test_unsaved_values_and_reuse_stored_secret(client, tested):
    created = create(client).json()
    result = client.post("/api/destinations/test",
                         json={"type": "postgres", "config": SERVER, "id": created["id"]})
    assert result.json()["ok"] is True and tested[-1][1] == {"password": "db-secret"}
    without = client.post("/api/destinations/test", json={"type": "postgres", "config": SERVER})
    assert without.status_code == 422


def test_platform_destination_stores_no_credentials(tmp_path, tested):
    client, database = make_client(tmp_path)
    response = create(client, name="Platform", config={"platform": True,
                                                       "database": "analytics"}, secret=None)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["hasSecret"] is False
    assert body["target"] == "Platform PostgreSQL · analytics · schema raw"
    assert body["config"]["host"] is None and "platform-secret" not in response.text
    with database.session() as session:
        assert session.scalar(select(Destination.secret)) is None
    wrong_db = create(client, name="X", config={"platform": True, "database": "other"})
    assert wrong_db.json()["detail"]["fields"] == {"database": "Choose one of: analytics"}


def test_platform_option_absent_without_platform_db(tmp_path, tested):
    client, _ = make_client(tmp_path, platform=False)
    assert client.get("/api/destination-types").json()["platform"] is None
    refused = create(client, config={"platform": True, "database": "analytics"})
    assert refused.status_code == 422


def test_saved_test_get_and_delete(client):
    created = create(client, config={**SERVER, "database": "down"}).json()
    retest = client.post(f"/api/destinations/{created['id']}/test").json()
    assert retest["test"]["ok"] is False
    assert client.get(f"/api/destinations/{created['id']}").json()["lastTest"]["ok"] is False
    assert client.delete(f"/api/destinations/{created['id']}").status_code == 204
    assert client.get(f"/api/destinations/{created['id']}").status_code == 404


def test_destinations_require_sign_in(tmp_path, tested):
    client, _ = make_client(tmp_path)
    client.post("/api/auth/logout")
    assert client.get("/api/destinations").status_code == 401
    assert client.get("/api/destination-types").status_code == 401


# -- the real PostgreSQL test against an unreachable server ---------------------------

@pytest.mark.skipif(sys.platform == "win32", reason="Windows reports a closed local port as a "
                    "timeout, not a refused connection; the platform itself runs on Linux")
def test_real_test_explains_a_refused_connection():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = {**SERVER, "host": "127.0.0.1", "port": port, "sslmode": "disable"}
    settings = Settings.from_env({"RUNTIME_DATABASE_URL": "sqlite://",
                                  "RUNTIME_SECRET_KEY": "s" * 32})
    result = PostgresDestination().test(config, {"password": "hunter2-secret"}, settings)
    assert result.ok is False
    assert result.checks[0].detail.startswith(f"Nothing accepts connections on 127.0.0.1:{port}")
    assert "hunter2-secret" not in result.message
