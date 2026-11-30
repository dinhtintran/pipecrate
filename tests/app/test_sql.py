"""SQL editor: running queries, JSON values, browsing, and saved queries."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
import trino.exceptions as errors

from pipecrate import sql
from pipecrate.settings import Settings
from pipecrate.sql import EngineUnavailable, QueryError, browse, cell, run_query

from app_helpers import app_parts  # noqa: F401 - fixture

LAKE = Settings.from_env({
    "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
    "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
    "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
    "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "a", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "b",
    "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"}).lakehouse


class FakeCursor:
    def __init__(self, rows, description, error=None):
        self.rows, self.description, self.error = rows, description, error
        self.executed, self.cancelled = None, False

    def execute(self, statement):
        self.executed = statement
        if self.error:
            raise self.error

    def fetchmany(self, n):
        return self.rows[:n]

    def cancel(self):
        self.cancelled = True


def fake(rows=(), description=(("id", "integer"),), error=None):
    cursor = FakeCursor(list(rows), list(description), error)
    seen = {}

    def connect(lake, schema):
        seen["schema"] = schema

        class Connection:
            def cursor(self):
                return cursor
        return Connection()
    return connect, cursor, seen


def user_error(message, name="SYNTAX_ERROR", line=1, column=8):
    return errors.TrinoUserError({"message": message, "errorName": name,
                                  "errorType": "USER_ERROR",
                                  "errorLocation": {"lineNumber": line, "columnNumber": column}})


def test_runs_one_statement_and_caps_rows():
    connect, cursor, seen = fake(rows=[(i,) for i in range(5)])
    result = run_query(LAKE, "  SELECT id FROM t;  ", "raw", limit=3, connect=connect)
    assert cursor.executed == "SELECT id FROM t" and seen["schema"] == "raw"
    assert result["columns"] == [{"name": "id", "type": "integer"}]
    assert result["rows"] == [[0], [1], [2]] and result["rowCount"] == 3
    assert result["truncated"] is True and cursor.cancelled
    whole = run_query(LAKE, "SELECT 1", limit=10, connect=fake(rows=[(1,)])[0])
    assert whole["truncated"] is False
    with pytest.raises(QueryError, match="Write a query"):
        run_query(LAKE, " ;; ".strip(";"), connect=connect)


def test_errors_carry_position_and_explain_read_only():
    connect, _, _ = fake(error=user_error("line 2:5: mismatched input", line=2, column=5))
    with pytest.raises(QueryError) as caught:
        run_query(LAKE, "SELEC 1", connect=connect)
    assert (caught.value.line, caught.value.column) == (2, 5)
    denied = fake(error=user_error("Access Denied: Cannot drop table raw.t",
                                   name="PERMISSION_DENIED"))[0]
    with pytest.raises(QueryError, match="read-only"):
        run_query(LAKE, "DROP TABLE raw.t", connect=denied)
    down = fake(error=errors.TrinoConnectionError("refused"))[0]
    with pytest.raises(EngineUnavailable):
        run_query(LAKE, "SELECT 1", connect=down)


def test_values_become_json():
    moment = dt.datetime(2026, 11, 29, 8, 30, tzinfo=dt.UTC)
    assert cell(Decimal("249000.50")) == "249000.50"
    assert cell(moment) == "2026-11-29T08:30:00+00:00"
    assert cell(dt.date(2026, 1, 2)) == "2026-01-02"
    assert cell(b"\x01\xff") == "0x01ff"
    assert cell(float("nan")) == "nan" and cell(1.5) == 1.5
    assert cell([Decimal("1"), None]) == ["1", None]
    assert cell({"k": dt.time(1, 2)}) == {"k": "01:02:00"}
    assert cell(uuid.UUID(int=1)) == "00000000-0000-0000-0000-000000000001"
    assert len(cell("x" * 5000)) == sql.MAX_CELL


def test_browse_hides_internal_tables():
    rows = [("raw", "_dlt_loads", "load_id", "varchar"),
            ("raw", "_pc_stage_shop_customers", "id", "integer"),
            ("raw", "shop_customers", "id", "integer"),
            ("raw", "shop_customers", "name", "varchar"),
            ("marts", "daily", "day", "date")]
    connect, cursor, _ = fake(rows=rows)
    found = browse(LAKE, connect=connect)
    assert "information_schema" in cursor.executed and "'system'" in cursor.executed
    assert found["schemas"] == [
        {"name": "raw", "tables": [{"name": "shop_customers", "columns": [
            {"name": "id", "type": "integer"}, {"name": "name", "type": "varchar"}]}]},
        {"name": "marts", "tables": [{"name": "daily", "columns": [
            {"name": "day", "type": "date"}]}]}]


def test_query_api(app_parts, monkeypatch):
    client, _, _ = app_parts
    # The default test settings have no lakehouse.
    assert client.post("/api/sql/query", json={"sql": "SELECT 1"}).status_code == 409
    client.app.state.settings = Settings.from_env({
        "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
        "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "a", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "b",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"})
    connect, cursor, seen = fake(rows=[(1,)])
    monkeypatch.setattr(sql, "_connect", connect)
    ok = client.post("/api/sql/query", json={"sql": "SELECT 1", "schema": "raw", "limit": 5})
    assert ok.status_code == 200 and ok.json()["rows"] == [[1]] and seen["schema"] == "raw"
    assert client.post("/api/sql/query", json={"sql": "x", "schema": "Bad;"}).status_code == 422
    cursor.error = user_error("line 1:1: boom", line=1, column=1)
    bad = client.post("/api/sql/query", json={"sql": "boom"})
    assert bad.status_code == 400
    assert bad.json()["detail"] == {"message": "line 1:1: boom", "line": 1, "column": 1}


def test_saved_queries(app_parts):
    client, _, _ = app_parts
    created = client.post("/api/queries", json={"name": "  Top   customers ",
                                                "sql": "SELECT 1", "schema": "raw"})
    assert created.status_code == 201
    saved = created.json()
    assert (saved["name"], saved["schema"]) == ("Top customers", "raw")
    assert client.post("/api/queries", json={"name": "top customers",
                                             "sql": "SELECT 2"}).status_code == 409
    updated = client.put(f"/api/queries/{saved['id']}",
                         json={"name": "Top customers", "sql": "SELECT 2"}).json()
    assert updated["sql"] == "SELECT 2" and updated["schema"] is None
    assert [q["name"] for q in client.get("/api/queries").json()] == ["Top customers"]
    assert client.delete(f"/api/queries/{saved['id']}").status_code == 204
    assert client.get(f"/api/queries/{saved['id']}").status_code == 404
