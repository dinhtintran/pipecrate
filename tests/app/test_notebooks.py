"""Notebooks: saving, SQL and Python cells, kernel sessions and sql() from kernels."""

from __future__ import annotations

import threading
import time

import pytest

from pipecrate import sql
from pipecrate.db import User
from pipecrate.kernels import TABLE_MIME, GatewayError, KernelGone, Kernels, Output
from pipecrate.settings import Settings

from app_helpers import app_parts  # noqa: F401 - fixture

LAKE_ENV = {
    "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
    "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
    "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
    "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "a", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "b",
    "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080",
    "RUNTIME_NOTEBOOK_GATEWAY_URL": "http://notebooks:8888",
    "RUNTIME_NOTEBOOK_GATEWAY_TOKEN": "t" * 32}


class FakeGateway:
    """Kernels that echo the code they get."""

    def __init__(self):
        self.started: list[str] = []
        self.stopped: list[str] = []
        self.interrupted: list[str] = []
        self.code: list[tuple[str, str, bool]] = []
        self.gone: set[str] = set()

    def start(self):
        kernel_id = f"k{len(self.started) + 1}"
        self.started.append(kernel_id)
        return kernel_id

    def kernels(self):
        return [k for k in self.started if k not in self.stopped]

    def shutdown(self, kernel_id):
        self.stopped.append(kernel_id)

    def interrupt(self, kernel_id):
        self.interrupted.append(kernel_id)

    def execute(self, kernel_id, code, silent=False):
        if kernel_id in self.gone:
            raise KernelGone()
        self.code.append((kernel_id, code, silent))
        return {"status": "ok", "executionCount": None if silent else len(self.code),
                "items": [{"type": "text", "text": code}], "elapsedMs": 1}


@pytest.fixture
def client(app_parts):
    client, _, _ = app_parts
    gateway = FakeGateway()
    client.app.state.settings = Settings.from_env(LAKE_ENV)
    client.app.state.kernels = Kernels(None, gateway=gateway)
    return client, gateway


def test_settings():
    notebooks = Settings.from_env(LAKE_ENV).notebooks
    assert notebooks.gateway_url == "http://notebooks:8888"
    assert Settings.from_env({**LAKE_ENV, "RUNTIME_NOTEBOOK_GATEWAY_URL": ""}).notebooks is None
    with pytest.raises(ValueError, match="at least"):
        Settings.from_env({**LAKE_ENV, "RUNTIME_NOTEBOOK_GATEWAY_TOKEN": "short"})


def test_output_collects_kernel_messages():
    out = Output()
    parent = {"msg_id": "m1"}
    messages = [
        {"msg_type": "status", "parent_header": {"msg_id": "other"},
         "content": {"execution_state": "idle"}},
        {"msg_type": "stream", "parent_header": parent, "content": {"name": "stdout",
                                                                   "text": "a\n"}},
        {"msg_type": "stream", "parent_header": parent, "content": {"name": "stdout",
                                                                   "text": "b\n"}},
        {"msg_type": "execute_result", "parent_header": parent, "content": {"data": {
            "text/plain": "df", "text/html": "<table>",
            TABLE_MIME: {"columns": [{"name": "x", "type": "int64"}], "rows": [[1]],
                         "rowCount": 1, "truncated": False}}}},
        {"msg_type": "display_data", "parent_header": parent, "content": {"data": {
            "text/plain": "<Figure>", "image/png": "iVBO\nRw=="}}},
        {"msg_type": "error", "parent_header": parent, "content": {
            "ename": "ValueError", "evalue": "bad", "traceback": ["\x1b[31mValueError\x1b[39m"]}},
    ]
    for message in messages:
        out.add(message, "m1")
    assert not out.done
    out.add({"msg_type": "status", "parent_header": parent,
             "content": {"execution_state": "idle"}}, "m1")
    # The reply can come after idle; the run ends only when both arrived.
    assert not out.done
    out.add({"msg_type": "execute_reply", "parent_header": parent,
             "content": {"status": "error", "execution_count": 3}}, "m1")
    result = out.result(5)
    assert out.done and result["status"] == "error" and result["executionCount"] == 3
    assert result["items"] == [
        {"type": "stream", "name": "stdout", "text": "a\nb\n"},
        {"type": "table", "columns": [{"name": "x", "type": "int64"}], "rows": [[1]],
         "rowCount": 1, "truncated": False},
        {"type": "image", "mime": "image/png", "data": "iVBORw=="},
        {"type": "error", "ename": "ValueError", "evalue": "bad", "traceback": "ValueError"}]


def test_output_limits_and_kernel_death(monkeypatch):
    monkeypatch.setattr("pipecrate.kernels.MAX_OUTPUT", 10)
    out = Output()
    parent = {"msg_id": "m"}
    for text in ("12345", "67890", "abc", "def"):
        out.add({"msg_type": "stream", "parent_header": parent,
                 "content": {"name": "stdout", "text": text}}, "m")
    assert out.items[0]["text"] == "1234567890" and "only the first part" in out.items[1]["text"]
    assert len(out.items) == 2
    out.add({"msg_type": "status", "parent_header": {},
             "content": {"execution_state": "restarting"}}, "m")
    assert out.done and out.status == "error" and out.items[-1]["ename"] == "Python stopped"


def test_kernel_sessions():
    gateway = FakeGateway()
    kernels = Kernels(None, gateway=gateway)
    first = kernels.execute(1, 10, "x = 1")
    assert first["session"] == "new" and gateway.started == ["k1"]
    # The kernel learned its token first, silently.
    kernel_id, setup, silent = gateway.code[0]
    session = kernels.by_token(kernels._sessions[(1, 10)].token)
    assert silent and session.token in setup and session.kernel_id == "k1"
    assert kernels.execute(1, 10, "x")["session"] == "same"
    # Another user of the same notebook gets a separate session.
    kernels.execute(1, 11, "x")
    assert gateway.started == ["k1", "k2"]
    assert kernels.by_token("nope") is None
    # An idle kernel that the gateway stopped is replaced, and the reply says so.
    gateway.gone.add("k1")
    again = kernels.execute(1, 10, "x")
    assert again["session"] == "restarted" and gateway.started[-1] == "k3"
    assert kernels.status(1, 10) == {"available": True, "state": "idle"}
    assert kernels.interrupt(1, 10) is False  # nothing is running
    token = kernels._sessions[(1, 10)].token
    kernels.revoke_user(10)
    assert kernels.by_token(token) is None
    assert kernels.status(1, 11)["state"] == "idle"
    kernels.stop(1)
    assert set(gateway.stopped) == {"k2", "k3"}
    assert kernels.status(1, 10)["state"] == "off"


def test_slow_kernel_start_blocks_nothing_else():
    release, entered = threading.Event(), threading.Event()

    class SlowGateway(FakeGateway):
        def start(self):
            entered.set()
            assert release.wait(5)
            return super().start()

    gateway = SlowGateway()
    kernels = Kernels(None, gateway=gateway)
    results: list[dict] = []
    threads = [threading.Thread(target=lambda: results.append(kernels.execute(1, 10, "x")))
               for _ in range(2)]
    for thread in threads:
        thread.start()
    assert entered.wait(5)
    # While the kernel is starting, other operations answer at once.
    started = time.monotonic()
    assert kernels.by_token("nope") is None
    assert kernels.status(2, 10)["state"] == "off"
    kernels.stop(2)
    assert time.monotonic() - started < 1
    release.set()
    for thread in threads:
        thread.join(5)
    # Two callers for one (notebook, user) share one kernel.
    assert gateway.started == ["k1"] and len(results) == 2
    assert sorted(r["session"] for r in results) == ["new", "same"]


def test_kernels_without_gateway():
    kernels = Kernels(None)
    assert not kernels.available and kernels.status(1, 1)["available"] is False
    with pytest.raises(GatewayError):
        kernels.execute(1, 1, "x")
    kernels.reset()  # nothing to do


def test_notebook_crud(client):
    client, _ = client
    first = client.post("/api/notebooks", json={})
    assert first.status_code == 201
    nb = first.json()
    assert nb["name"] == "Untitled notebook" and nb["cells"][0]["type"] == "sql"
    assert nb["cells"][0]["schema"] == "raw"
    assert nb["python"] == {"available": True, "state": "off"}
    assert client.post("/api/notebooks", json={}).json()["name"] == "Untitled notebook 2"
    assert client.post("/api/notebooks", json={"name": "untitled NOTEBOOK"}).status_code == 409

    cells = [{"id": "a1", "type": "sql", "source": "SELECT 1", "schema": "raw",
              "output": {"status": "ok", "items": []}},
             {"id": "b2", "type": "python", "source": "print(1)"}]
    saved = client.put(f"/api/notebooks/{nb['id']}", json={
        "name": "  Sales   check ", "cells": cells, "baseUpdatedAt": nb["updatedAt"]})
    assert saved.status_code == 200
    body = saved.json()
    assert body["name"] == "Sales check" and body["cells"][1]["schema"] is None
    assert body["cells"][0]["output"] == {"status": "ok", "items": []}
    # A save based on an older version is refused.
    stale = client.put(f"/api/notebooks/{nb['id']}", json={
        "name": "Sales check", "cells": cells, "baseUpdatedAt": nb["updatedAt"]})
    assert stale.status_code == 409 and stale.json()["detail"]["conflict"] is True
    bad = [{"id": "a1", "type": "sql", "source": ""}, {"id": "a1", "type": "sql", "source": ""}]
    assert client.put(f"/api/notebooks/{nb['id']}",
                      json={"name": "x", "cells": bad}).status_code == 422
    assert client.put(f"/api/notebooks/{nb['id']}", json={
        "name": "x", "cells": [{"id": "a", "type": "r", "source": ""}]}).status_code == 422

    listed = client.get("/api/notebooks").json()
    assert listed[0]["name"] == "Sales check" and listed[0]["cellCount"] == 2
    assert listed[0]["kinds"] == ["python", "sql"]
    assert client.get(f"/api/notebooks/{nb['id']}").json()["cells"][0]["source"] == "SELECT 1"
    assert client.delete(f"/api/notebooks/{nb['id']}").status_code == 204
    assert client.get(f"/api/notebooks/{nb['id']}").status_code == 404


def test_run_cells(client, monkeypatch):
    client, gateway = client
    nb = client.post("/api/notebooks", json={}).json()
    calls = {}

    def run_query(lake, statement, schema=None, limit=sql.MAX_ROWS, connect=None,
                  max_rows=sql.MAX_ROWS):
        calls.update(statement=statement, schema=schema, limit=limit)
        if statement == "boom":
            raise sql.QueryError("line 1:1: mismatched input", 1, 1)
        return {"columns": [{"name": "n", "type": "integer"}], "rows": [[1]], "rowCount": 1,
                "truncated": False, "elapsedMs": 7}

    monkeypatch.setattr(sql, "run_query", run_query)
    url = f"/api/notebooks/{nb['id']}/run"
    ok = client.post(url, json={"type": "sql", "source": "SELECT 1", "schema": "raw"}).json()
    assert ok["status"] == "ok" and ok["items"][0]["type"] == "table"
    assert calls == {"statement": "SELECT 1", "schema": "raw", "limit": sql.MAX_ROWS}
    bad = client.post(url, json={"type": "sql", "source": "boom"}).json()
    assert bad["status"] == "error" and bad["items"][0]["line"] == 1

    py = client.post(url, json={"type": "python", "source": "print(2)"}).json()
    assert py["session"] == "new" and py["items"] == [{"type": "text", "text": "print(2)"}]
    status = client.get(f"/api/notebooks/{nb['id']}/python").json()
    assert status["state"] == "idle"
    assert client.post(f"/api/notebooks/{nb['id']}/python/restart").json()["state"] == "off"
    assert gateway.stopped == ["k1"]
    assert client.post("/api/notebooks/999/run",
                       json={"type": "python", "source": "1"}).status_code == 404

    client.app.state.kernels = Kernels(None)
    off = client.post(url, json={"type": "python", "source": "1"})
    assert off.status_code == 409 and "not set up" in off.json()["detail"]


def test_kernel_sql(client, monkeypatch):
    client, _ = client
    nb = client.post("/api/notebooks", json={}).json()
    client.post(f"/api/notebooks/{nb['id']}/run", json={"type": "python", "source": "1"})
    kernel = next(iter(client.app.state.kernels._sessions.values()))
    token = kernel.token
    seen = {}

    def run_query(lake, statement, schema=None, limit=sql.MAX_ROWS, connect=None,
                  max_rows=sql.MAX_ROWS):
        seen.update(limit=limit, max_rows=max_rows, schema=schema)
        if statement == "boom":
            raise sql.QueryError("nope", 2, 3)
        return {"columns": [], "rows": [], "rowCount": 0, "truncated": False, "elapsedMs": 1}

    monkeypatch.setattr(sql, "run_query", run_query)
    # No session cookie: only the kernel's token counts.
    client.cookies.clear()
    assert client.post("/api/kernel/sql", json={"sql": "SELECT 1"}).status_code == 401
    wrong = {"Authorization": "Bearer wrong"}
    assert client.post("/api/kernel/sql", json={"sql": "SELECT 1"},
                       headers=wrong).status_code == 401
    good = {"Authorization": f"Bearer {token}"}
    ok = client.post("/api/kernel/sql", json={"sql": "SELECT 1", "schema": "raw"}, headers=good)
    assert ok.status_code == 200 and seen == {"limit": 100_000, "max_rows": 100_000,
                                              "schema": "raw"}
    bad = client.post("/api/kernel/sql", json={"sql": "boom"}, headers=good)
    assert bad.status_code == 400 and bad.json()["detail"]["line"] == 2
    # The token does not open the rest of the API.
    assert client.get("/api/notebooks", headers=good).status_code == 401
    with client.app.state.db.session() as session:
        session.get(User, kernel.user_id).role = "viewer"
    assert client.post("/api/kernel/sql", json={"sql": "SELECT 1"}, headers=good).status_code == 403


def test_format_python_cell(client):
    client, _ = client
    done = client.post("/api/notebooks/format", json={"source": "x=[1,2 ,3]\nif x :print( x)"})
    assert done.status_code == 200
    assert done.json() == {"source": "x = [1, 2, 3]\nif x:\n    print(x)"}
    broken = client.post("/api/notebooks/format", json={"source": "def f(:\n  pass"})
    assert broken.status_code == 422
    assert "syntax error" in broken.json()["detail"] and "cell.py" not in broken.json()["detail"]
    assert client.post("/api/notebooks/format", json={"source": "  \n"}).json()["source"] == "  \n"
