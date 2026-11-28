"""Fixtures and helpers shared by the runtime tests (test modules import the fixtures)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pipecrate_runtime import auth
from pipecrate_runtime.app import create_app
from pipecrate_runtime.connectors import Check, TestResult
from pipecrate_runtime.db import Database, Run
from pipecrate_runtime.destinations.postgres import PostgresDestination
from pipecrate_runtime.runner import Runner
from pipecrate_runtime.settings import Settings
from pipecrate_runtime.sources.sql import PostgresSource

HEADERS = {"X-PipeCrate-Client": "test"}
PASSWORD = "correct-horse-battery"
SOURCE = {"host": "db.example.com", "port": 5432, "database": "shop", "username": "reader",
          "sslmode": "require"}
DEST = {"host": "wh.example.com", "port": 5432, "database": "analytics", "username": "loader",
        "schema": "raw", "sslmode": "require"}
TABLES = [{"name": "customers", "mode": "merge", "cursor": "updated_at"},
          {"name": "events", "mode": "full", "cursor": None}]


def ok_test(self, config, secret, settings):
    return TestResult(True, [Check("connect", "Connect", True, "Connected.")])


@pytest.fixture
def app_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(PostgresSource, "test", ok_test)
    monkeypatch.setattr(PostgresDestination, "test", ok_test)
    settings = Settings.from_env({"RUNTIME_DATABASE_URL": f"sqlite:///{tmp_path / 'rt.db'}",
                                  "RUNTIME_SECRET_KEY": "s" * 32,
                                  "RUNTIME_ADMIN_PASSWORD": PASSWORD})
    db = Database(settings.database_url)
    db.migrate()
    with db.session() as session:
        auth.ensure_admin(session, settings)
    launched: list[int] = []
    runner = Runner(settings, db, launcher=lambda run_id, path: launched.append(run_id),
                    log_dir=tmp_path / "logs")
    client = TestClient(create_app(settings, db, runner=runner), headers=HEADERS)
    client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    return client, db, settings


@pytest.fixture
def setup(app_parts):
    client, db, settings = app_parts
    source = client.post("/api/sources", json={"name": "Shop DB", "type": "postgres",
                                               "config": SOURCE,
                                               "secret": {"password": "src-secret"}}).json()
    dest = client.post("/api/destinations", json={"name": "Warehouse", "type": "postgres",
                                                   "config": DEST,
                                                   "secret": {"password": "dst-secret"}}).json()
    return client, db, settings, source, dest


def new_connection(client, source, dest, **overrides):
    body = {"name": "Shop to warehouse", "sourceId": source["id"], "destinationId": dest["id"],
            "config": {"schema": "public", "tablePrefix": "shop_", "tables": TABLES}}
    return client.post("/api/connections", json=body | overrides)



class FakeProcess:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def queue_run(db, connection_id: int) -> int:
    with db.session() as session:
        run = Run(connection_id=connection_id, status="queued")
        session.add(run)
        session.flush()
        return run.id
