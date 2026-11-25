"""Sources, connections and runs: API rules, the runner, and the worker's failure path."""

from __future__ import annotations

import socket
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pipecrate_runtime import auth
from pipecrate_runtime.app import create_app
from pipecrate_runtime.connectors import Check, TestResult
from pipecrate_runtime.db import Database, Run, utcnow
from pipecrate_runtime.destinations.postgres import PostgresDestination
from pipecrate_runtime.runner import Runner
from pipecrate_runtime.settings import Settings
from pipecrate_runtime.sources.sql import PostgresSource, suggest_cursor
from pipecrate_runtime.worker import execute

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


# -- sources --------------------------------------------------------------------------

def test_source_catalog_and_crud(setup):
    client, _, _, source, _ = setup
    types = {t["id"]: t for t in client.get("/api/source-types").json()["types"]}
    assert types["postgres"]["available"] and types["mysql"]["available"]
    assert not types["ga4"]["available"]
    assert source["target"] == "db.example.com:5432 · shop" and source["hasSecret"]
    assert "src-secret" not in client.get("/api/sources").text
    mysql = client.post("/api/sources", json={"name": "Legacy", "type": "mysql",
                                              "config": {**SOURCE, "sslmode": "prefer"},
                                              "secret": {"password": "x"}})
    assert mysql.json()["detail"]["fields"] == {"sslmode": "Choose one of: disable, require"}


def test_discover_and_its_errors(setup, monkeypatch):
    client, _, _, source, _ = setup
    monkeypatch.setattr(PostgresSource, "discover", lambda self, c, s, schema: {
        "schemas": ["public"], "schema": schema or "public", "tables": []})
    assert client.get(f"/api/sources/{source['id']}/discover?schema=public").json()[
        "schema"] == "public"

    from sqlalchemy.exc import OperationalError

    def boom(self, c, s, schema):
        raise OperationalError("SELECT", {}, Exception("password src-secret rejected"))
    monkeypatch.setattr(PostgresSource, "discover", boom)
    failed = client.get(f"/api/sources/{source['id']}/discover")
    assert failed.status_code == 502 and "src-secret" not in failed.text


def test_cursor_suggestion():
    columns = [{"name": "id", "type": "INTEGER"}, {"name": "created_at", "type": "TIMESTAMP"},
               {"name": "Updated_At", "type": "TIMESTAMP WITH TIME ZONE"}]
    assert suggest_cursor(columns) == "Updated_At"
    assert suggest_cursor([{"name": "updated_at", "type": "TEXT"}]) is None


# -- connections ----------------------------------------------------------------------

def test_create_connection_and_view(setup):
    client, _, _, source, dest = setup
    created = new_connection(client, source, dest)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source"]["name"] == "Shop DB" and body["destination"]["schema"] == "raw"
    assert body["config"]["tables"][1] == {"name": "events", "mode": "full", "cursor": None}
    assert body["lastRun"] is None


@pytest.mark.parametrize("config, field", [
    ({"schema": "public", "tables": []}, "tables"),
    ({"schema": "public", "tables": [{"name": "a", "mode": "merge"}]}, "tables"),
    ({"schema": "public", "tables": [{"name": "a", "mode": "full"}] * 2}, "tables"),
    ({"schema": "public", "tablePrefix": "Shop-", "tables": TABLES}, "tablePrefix"),
    ({"schema": "public", "tables": [{"name": "a", "mode": "upsert"}]}, "tables"),
])
def test_connection_config_is_validated(setup, config, field):
    client, _, _, source, dest = setup
    response = new_connection(client, source, dest, config=config)
    assert response.status_code == 422
    assert field in response.json()["detail"]["fields"]


def test_connection_refs_and_names(setup):
    client, _, _, source, dest = setup
    missing = new_connection(client, source, dest, sourceId=999)
    assert missing.json()["detail"]["fields"] == {"sourceId": "Choose a source."}
    assert new_connection(client, source, dest).status_code == 201
    assert new_connection(client, source, dest, name="shop TO warehouse").status_code == 409


def test_in_use_sources_and_destinations_cannot_be_deleted(setup):
    client, _, _, source, dest = setup
    new_connection(client, source, dest)
    refused = client.delete(f"/api/sources/{source['id']}")
    assert refused.status_code == 409 and "Shop to warehouse" in refused.json()["detail"]
    assert client.delete(f"/api/destinations/{dest['id']}").status_code == 409


def test_runs_queue_once_and_block_edits(setup):
    client, _, _, source, dest = setup
    connection = new_connection(client, source, dest).json()
    run = client.post(f"/api/connections/{connection['id']}/runs", json={"fullReload": True})
    assert run.status_code == 201 and run.json()["status"] == "queued"
    assert run.json()["fullReload"] is True
    again = client.post(f"/api/connections/{connection['id']}/runs", json={})
    assert again.status_code == 409
    body = {"name": "Renamed", "sourceId": source["id"], "destinationId": dest["id"],
            "config": connection["config"]}
    assert client.put(f"/api/connections/{connection['id']}", json=body).status_code == 409
    assert client.delete(f"/api/connections/{connection['id']}").status_code == 409
    listed = client.get("/api/runs").json()
    assert [(r["connectionName"], r["status"]) for r in listed] == [
        ("Shop to warehouse", "queued")]
    detail = client.get(f"/api/runs/{run.json()['id']}").json()
    assert detail["log"] == "" and detail["tables"] == {}
    assert client.get(f"/api/connections/{connection['id']}").json()["lastRun"]["id"] == \
        run.json()["id"]


# -- runner ---------------------------------------------------------------------------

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


def test_runner_claims_limits_and_records_crashes(setup, tmp_path):
    client, db, settings, source, dest = setup
    ids = [new_connection(client, source, dest, name=f"c{i}").json()["id"] for i in range(3)]
    runs = [queue_run(db, cid) for cid in ids]
    processes: dict[int, FakeProcess] = {}

    def launcher(run_id, path):
        path.write_text("starting\npassword is src-secret and dst-secret\n")
        processes[run_id] = FakeProcess()
        return processes[run_id]

    runner = Runner(settings, db, max_parallel=2, launcher=launcher, log_dir=tmp_path)
    runner.tick()
    assert sorted(processes) == runs[:2]  # capacity 2; the third waits
    live = runner.live_log(runs[0])
    assert "src-secret" not in live and "dst-secret" not in live and "******" in live

    processes[runs[0]].code = 3  # died without recording an outcome
    runner.tick()
    assert sorted(processes) == runs  # the freed slot starts the third run
    with db.session() as session:
        crashed = session.get(Run, runs[0])
        assert crashed.status == "failed" and "exit code 3" in crashed.error
        assert "starting" in crashed.log and "src-secret" not in crashed.log


def test_runner_recovery_fails_interrupted_runs(setup):
    client, db, settings, source, dest = setup
    connection = new_connection(client, source, dest).json()
    run_id = queue_run(db, connection["id"])
    with db.session() as session:
        session.get(Run, run_id).status = "running"
    Runner(settings, db, launcher=lambda *a: None).recover()
    with db.session() as session:
        run = session.get(Run, run_id)
        assert run.status == "failed" and "restarted" in run.error


# -- worker ---------------------------------------------------------------------------

def test_worker_records_a_clear_failure(setup, monkeypatch):
    client, db, settings, source, dest = setup
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.undo()  # the real source code path; nothing listens on `port`
    source_body = {"name": "Shop DB", "type": "postgres",
                   "config": {**SOURCE, "host": "127.0.0.1", "port": port, "sslmode": "disable"},
                   "secret": {"password": "src-secret"}}
    client.put(f"/api/sources/{source['id']}", json=source_body)
    connection = new_connection(client, source, dest).json()
    run_id = queue_run(db, connection["id"])
    assert execute(run_id, settings, db) == "failed"
    with db.session() as session:
        run = session.scalar(select(Run).where(Run.id == run_id))
        assert run.status == "failed" and run.finished_at <= utcnow()
        assert "refused" in run.error.lower() and "src-secret" not in run.error


def test_worker_cli_rejects_bad_arguments():
    result = subprocess.run([sys.executable, "-m", "pipecrate_runtime.worker", "abc"],
                            capture_output=True, text=True)
    assert result.returncode == 2 and "usage" in result.stderr
