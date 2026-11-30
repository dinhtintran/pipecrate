"""Dashboards: tile SQL, tile checks, the result cache, the API and cache invalidation."""

from __future__ import annotations

from datetime import timedelta

import pytest

from pipecrate import charts, worker
from pipecrate import sql as engine
from pipecrate.charts import TileError, check, compile_source
from pipecrate.db import Run, TileResult, utcnow
from pipecrate.settings import Settings

from app_helpers import app_parts, new_connection, queue_run, setup  # noqa: F401 - fixtures

LAKE = {"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
        "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "a", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "b",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"}
REVENUE = {"mode": "table", "schema": "mart", "table": "daily_revenue", "x": "day",
           "bucket": "month", "series": "category",
           "measures": [{"agg": "sum", "column": "revenue"}, {"agg": "count"}]}
BAR = {"type": "bar"}
RESULT = {"columns": [{"name": "day", "type": "date"}], "rows": [["2026-11-01"]], "rowCount": 1,
          "truncated": False, "elapsedMs": 3}


# -- SQL --------------------------------------------------------------------------------

def test_table_sources_become_grouped_queries():
    assert compile_source(REVENUE) == (
        'SELECT date_trunc(\'month\', "day") AS "day", "category", sum("revenue") AS '
        '"sum_revenue", count(*) AS "count" FROM "mart"."daily_revenue" GROUP BY 1, 2 '
        "ORDER BY 1, 2 LIMIT 1000")
    top = {**REVENUE, "bucket": None, "series": None, "sort": "value_desc", "limit": 10,
           "measures": [{"agg": "count_distinct", "column": "customer_id"}]}
    assert compile_source(top) == (
        'SELECT "day" AS "day", count(DISTINCT "customer_id") AS "count_distinct_customer_id" '
        'FROM "mart"."daily_revenue" GROUP BY 1 ORDER BY 2 DESC LIMIT 10')
    kpi = {"mode": "table", "schema": "raw", "table": "orders", "measures": [{"agg": "count"}]}
    assert compile_source(kpi) == 'SELECT count(*) AS "count" FROM "raw"."orders" LIMIT 1000'


def test_raw_rows_sql_and_identifiers_are_quoted():
    rows = {"mode": "table", "schema": "raw", "table": 'we"ird', "columns": ["a", 'b"c'],
            "limit": 99999}
    assert compile_source(rows) == 'SELECT "a", "b""c" FROM "raw"."we""ird" LIMIT 5000'
    assert compile_source({"mode": "table", "schema": "raw", "table": "t"}) == \
        'SELECT * FROM "raw"."t" LIMIT 1000'
    assert compile_source({"mode": "sql", "sql": "  SELECT 1;; "}) == "SELECT 1"
    # Values written into the SQL as they are must be known ones.
    with pytest.raises(TileError):
        compile_source({**REVENUE, "bucket": "month', 1) --"})
    with pytest.raises(TileError):
        compile_source({**REVENUE, "measures": [{"agg": "sum); DROP", "column": "x"}]})


def test_tiles_need_the_right_kind_of_source():
    check(REVENUE, BAR)
    check(None, {"type": "text"})
    check({"mode": "sql", "sql": "SELECT 1"}, {"type": "kpi"})
    bad = [
        (REVENUE, {"type": "gauge"}, "Unknown tile type"),
        (REVENUE, {"type": "text"}, "no data source"),
        (None, BAR, "Choose a table"),
        ({"mode": "sql", "sql": " "}, BAR, "Write a query"),
        ({"mode": "table", "schema": "mart"}, BAR, "Choose a table"),
        ({**REVENUE, "x": None}, BAR, "horizontal axis"),
        ({**REVENUE, "measures": []}, BAR, "at least one value"),
        (REVENUE, {"type": "pie"}, "one value, without a series"),
        (REVENUE, {"type": "kpi"}, "exactly one calculation"),
        ({**REVENUE, "measures": [{"agg": "sum"}]}, BAR, "column to calculate"),
    ]
    for source, viz, message in bad:
        with pytest.raises(TileError, match=message):
            check(source, viz)


# -- cache ------------------------------------------------------------------------------

def test_results_are_cached_until_the_query_changes_expires_or_new_data_arrives(app_parts):
    client, db, _ = app_parts
    settings = Settings.from_env(LAKE)
    dash = client.post("/api/dashboards", json={"name": "Sales"}).json()
    tile = client.post(f"/api/dashboards/{dash['id']}/tiles",
                       json={"source": REVENUE, "viz": BAR}).json()
    calls: list[str] = []

    def run(lake, sql, schema, limit, max_rows):
        calls.append(sql)
        assert schema is None and limit == max_rows == charts.MAX_ROWS
        return RESULT

    first = charts.data(db, settings.lakehouse, tile["id"], REVENUE, run=run)
    again = charts.data(db, settings.lakehouse, tile["id"], REVENUE, run=run)
    assert len(calls) == 1 and first["rows"] == again["rows"] and again["cachedAt"]
    charts.data(db, settings.lakehouse, tile["id"], REVENUE, refresh=True, run=run)
    changed = {**REVENUE, "bucket": "day"}
    charts.data(db, settings.lakehouse, tile["id"], changed, run=run)
    assert len(calls) == 3 and "'day'" in calls[-1]
    with db.session() as session:
        session.get(TileResult, tile["id"]).computed_at = utcnow() - timedelta(hours=1)
    charts.data(db, settings.lakehouse, tile["id"], changed, run=run)
    assert len(calls) == 4
    charts.invalidate(db)
    charts.data(db, settings.lakehouse, tile["id"], changed, run=run)
    assert len(calls) == 5


def test_a_run_that_succeeds_drops_cached_results(setup):
    client, db, _, source, dest = setup
    dash = client.post("/api/dashboards", json={"name": "Sales"}).json()
    tile = client.post(f"/api/dashboards/{dash['id']}/tiles",
                       json={"source": REVENUE, "viz": BAR}).json()
    connection = new_connection(client, source, dest).json()["id"]

    def cached() -> bool:
        with db.session() as session:
            return session.get(TileResult, tile["id"]) is not None

    def finish(status):
        run_id = queue_run(db, connection)
        with db.session() as session:
            session.get(Run, run_id).status = "running"
            session.merge(TileResult(tile_id=tile["id"], query_hash="x", result=RESULT))
        worker._finish(db, run_id, status)

    finish("failed")
    assert cached()  # a failed run brings no new data
    finish("succeeded")
    assert not cached()  # gone at the moment the run is marked succeeded


# -- API --------------------------------------------------------------------------------

def test_dashboards_and_tiles_api(app_parts):
    client, _, _ = app_parts
    made = client.post("/api/dashboards", json={"name": "  Sales   overview ",
                                                "description": "Monthly"})
    assert made.status_code == 201
    dash = made.json()
    assert dash["name"] == "Sales overview" and dash["tiles"] == []
    assert client.post("/api/dashboards", json={"name": "sales OVERVIEW"}).status_code == 409

    path = f"/api/dashboards/{dash['id']}/tiles"
    bar = client.post(path, json={"title": "Revenue", "source": REVENUE, "viz": BAR, "width": 8})
    note = client.post(path, json={"title": "Read me", "viz": {"type": "text", "text": "Hi"},
                                   "width": 4})
    assert bar.status_code == note.status_code == 201
    bad = client.post(path, json={"source": REVENUE, "viz": {"type": "pie"}})
    assert bad.status_code == 422 and "without a series" in bad.json()["detail"]["message"]
    assert client.post(path, json={"viz": BAR, "width": 5}).status_code == 422
    assert client.post(path, json={"source": {**REVENUE, "bucket": "hour"},
                                   "viz": BAR}).status_code == 422

    tiles = client.get(f"/api/dashboards/{dash['id']}").json()["tiles"]
    assert [t["title"] for t in tiles] == ["Revenue", "Read me"]
    assert tiles[0]["source"]["measures"][1] == {"agg": "count"}
    ordered = client.put(f"/api/dashboards/{dash['id']}/order", json={"tiles": [
        {"id": note.json()["id"], "width": 12}, {"id": bar.json()["id"]}]}).json()
    assert [(t["title"], t["width"]) for t in ordered["tiles"]] == [("Read me", 12),
                                                                     ("Revenue", 8)]
    assert client.put(f"/api/dashboards/{dash['id']}/order",
                      json={"tiles": [{"id": 999}]}).status_code == 404

    tile_path = f"{path}/{bar.json()['id']}"
    edited = client.put(tile_path, json={"title": "Orders", "viz": {"type": "kpi"},
                                         "source": {**REVENUE, "measures": [{"agg": "count"}]}})
    assert edited.status_code == 200 and edited.json()["viz"]["type"] == "kpi"
    assert client.get("/api/dashboards").json()[0]["tileCount"] == 2
    assert client.delete(tile_path).status_code == 204
    assert client.delete(tile_path).status_code == 404
    assert client.delete(f"/api/dashboards/{dash['id']}").status_code == 204
    assert client.get(f"/api/dashboards/{dash['id']}").status_code == 404


def test_tile_data_and_preview(app_parts, monkeypatch):
    client, _, _ = app_parts
    dash = client.post("/api/dashboards", json={"name": "Sales"}).json()
    tile = client.post(f"/api/dashboards/{dash['id']}/tiles",
                       json={"source": REVENUE, "viz": BAR}).json()
    note = client.post(f"/api/dashboards/{dash['id']}/tiles",
                       json={"viz": {"type": "text", "text": "x"}}).json()
    data_path = f"/api/dashboards/{dash['id']}/tiles/{tile['id']}/data"
    assert client.get(data_path).status_code == 409  # no lakehouse on this platform
    client.app.state.settings = Settings.from_env(LAKE)

    def run_query(lake, statement, schema=None, limit=engine.MAX_ROWS, connect=None,
                  max_rows=engine.MAX_ROWS):
        if "nope" in statement:
            raise engine.QueryError("Column 'nope' cannot be resolved", 1, 8)
        return RESULT

    monkeypatch.setattr(engine, "run_query", run_query)
    monkeypatch.setattr(charts, "data", lambda db, lake, tile_id, source, refresh:
                        {**run_query(lake, compile_source(source)), "cachedAt": "now"})
    got = client.get(data_path).json()
    assert got["rows"] == [["2026-11-01"]] and got["cachedAt"] == "now"
    assert client.get(f"/api/dashboards/{dash['id']}/tiles/{note['id']}/data").status_code == 409
    assert client.get(f"/api/dashboards/{dash['id']}/tiles/999/data").status_code == 404

    preview = client.post("/api/tiles/preview", json={"source": {"mode": "sql",
                                                                 "sql": "SELECT 1"},
                                                      "viz": {"type": "table"}})
    assert preview.status_code == 200 and preview.json()["sql"] == "SELECT 1"
    failed = client.post("/api/tiles/preview", json={"source": {"mode": "sql",
                                                                "sql": "SELECT nope"},
                                                     "viz": {"type": "table"}})
    assert failed.status_code == 400 and failed.json()["detail"]["line"] == 1
    invalid = client.post("/api/tiles/preview", json={"source": REVENUE, "viz": {"type": "kpi"}})
    assert invalid.status_code == 422
