"""End-to-end: dashboard tiles read lakehouse tables through Trino, read-only, with a cache
that new data clears.

Run with: uv run pytest -m integration -k dashboards_lakehouse
"""

import time

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
SALES = """SELECT * FROM (VALUES
  (DATE '2026-10-03', 'Coffee', 120), (DATE '2026-10-20', 'Tea', 80),
  (DATE '2026-11-02', 'Coffee', 200), (DATE '2026-11-15', 'Coffee', 50),
  (DATE '2026-11-28', 'Tea', 30)) AS t(day, category, revenue)"""


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path)
    stack.up()
    yield stack
    stack.destroy()


def run_transformation(client: httpx.Client, transformation_id: int) -> dict:
    started = client.post(f"/api/transformations/{transformation_id}/runs")
    assert started.status_code == 201, started.text
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{started.json()['id']}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(1)
    raise AssertionError("the transformation did not finish")


def test_tiles_query_the_lakehouse_with_a_cache(stack):
    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=120)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": stack.env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    sales = client.post("/api/transformations", json={
        "name": "Sales", "sql": SALES, "schema": "mart", "table": "sales", "mode": "overwrite",
        "keys": [], "schedule": {"kind": "manual"}, "afterConnectionId": None}).json()
    assert run_transformation(client, sales["id"])["status"] == "succeeded"

    dash = client.post("/api/dashboards", json={"name": "Sales"}).json()
    table = {"mode": "table", "schema": "mart", "table": "sales"}

    def add(viz, source):
        made = client.post(f"/api/dashboards/{dash['id']}/tiles",
                           json={"viz": viz, "source": source})
        assert made.status_code == 201, made.text
        return f"/api/dashboards/{dash['id']}/tiles/{made.json()['id']}/data"

    total = add({"type": "kpi"}, {**table, "measures": [{"agg": "sum", "column": "revenue"}]})
    monthly = add({"type": "bar"}, {**table, "x": "day", "bucket": "month", "series": "category",
                                    "measures": [{"agg": "sum", "column": "revenue"}]})
    ranked = add({"type": "table"}, {"mode": "sql", "sql": (
        "SELECT category, sum(revenue) AS r FROM mart.sales GROUP BY 1 ORDER BY 2 DESC")})

    first = client.get(total).json()
    assert first["rows"] == [[480]], first
    rows = client.get(monthly).json()["rows"]
    assert [(r[0][:7], r[1], r[2]) for r in rows] == [
        ("2026-10", "Coffee", 120), ("2026-10", "Tea", 80), ("2026-11", "Coffee", 250),
        ("2026-11", "Tea", 30)]
    assert client.get(ranked).json()["rows"] == [["Coffee", 370], ["Tea", 110]]

    # The second read comes from the cache; a successful run clears it.
    assert client.get(total).json()["cachedAt"] == first["cachedAt"]
    assert run_transformation(client, sales["id"])["status"] == "succeeded"
    assert client.get(total).json()["cachedAt"] != first["cachedAt"]

    # Tiles are read-only, like the SQL editor.
    denied = client.post("/api/tiles/preview", json={
        "viz": {"type": "table"}, "source": {"mode": "sql", "sql": "DROP TABLE mart.sales"}})
    assert denied.status_code == 400 and "read-only" in denied.json()["detail"]["message"]
    assert client.get(total).json()["rows"] == [[480]]
