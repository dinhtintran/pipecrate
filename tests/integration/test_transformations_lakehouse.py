"""End-to-end: transformations write tables into the lakehouse (overwrite, append, merge),
follow a connection, and fail with clear messages.

Run with: uv run pytest -m integration -k transformations_lakehouse
"""

import time

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path)
    stack.up()
    stack.psql("CREATE DATABASE shop", db="postgres")
    yield stack
    stack.destroy()


def finished(client: httpx.Client, path: str, accept=lambda run: True, timeout=300) -> dict:
    """The newest run listed at `path` that has ended and passes `accept`."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for run in client.get(path).json():
            if run["status"] not in ("queued", "running") and accept(run):
                return run
        time.sleep(1)
    raise AssertionError(f"no finished run at {path}")


def run_now(client: httpx.Client, transformation_id: int) -> dict:
    started = client.post(f"/api/transformations/{transformation_id}/runs")
    assert started.status_code == 201, started.text
    return finished(client, f"/api/runs?transformation={transformation_id}",
                    lambda run: run["id"] == started.json()["id"])


def body(name: str, table: str, sql: str, mode="overwrite", **extra) -> dict:
    return {"name": name, "sql": sql, "schema": "mart", "table": table, "mode": mode,
            "keys": [], "schedule": {"kind": "manual"}, "afterConnectionId": None} | extra


def test_transformations_write_follow_and_fail_clearly(stack):
    stack.psql("""
        CREATE TABLE customers (id int PRIMARY KEY, name text);
        INSERT INTO customers VALUES (1, 'An'), (2, 'Binh');""", db="shop")
    env = stack.env
    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=60)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    [lake] = [d for d in client.get("/api/destinations").json() if d["type"] == "lakehouse"]
    shop = client.post("/api/sources", json={
        "name": "Shop", "type": "postgres",
        "config": {"host": "postgres", "port": 5432, "database": "shop", "username": "pipecrate",
                   "sslmode": "disable"},
        "secret": {"password": env["POSTGRES_PASSWORD"]}}).json()
    connection = client.post("/api/connections", json={
        "name": "Shop to lakehouse", "sourceId": shop["id"], "destinationId": lake["id"],
        "config": {"schema": "public", "tablePrefix": "shop_",
                   "tables": [{"name": "customers", "mode": "full"}]}}).json()

    # A transformation cannot write into the schema that connections load into.
    clash = client.post("/api/transformations", json=body(
        "Bad", "x", "SELECT 1 AS id", schema="raw"))
    assert clash.status_code == 422 and "schema" in clash.json()["detail"]["fields"]

    # Overwrite, following the connection: it runs by itself after each successful load.
    names = client.post("/api/transformations", json=body(
        "Names", "names", "SELECT id, name FROM raw.shop_customers -- last line comment",
        afterConnectionId=connection["id"]))
    assert names.status_code == 201, names.text
    names = names.json()
    assert client.post(f"/api/connections/{connection['id']}/runs", json={}).status_code == 201
    chained = finished(client, f"/api/runs?transformation={names['id']}",
                       lambda run: run["trigger"] == "connection")
    assert chained["status"] == "succeeded", chained
    assert chained["tables"] == {"mart.names": 2} and chained["rowsLoaded"] == 2
    assert stack.trino("SELECT listagg(name, ',') WITHIN GROUP (ORDER BY id) "
                       "FROM lakehouse.mart.names") == "An,Binh"

    stack.psql("INSERT INTO customers VALUES (3, 'Chi');", db="shop")
    assert client.post(f"/api/connections/{connection['id']}/runs", json={}).status_code == 201
    again = finished(client, f"/api/runs?transformation={names['id']}",
                     lambda run: run["trigger"] == "connection" and run["id"] > chained["id"])
    assert again["status"] == "succeeded", again
    assert stack.trino("SELECT count(*) FROM lakehouse.mart.names") == "3"  # replaced, not added

    # Append adds the query's rows on every run (the table is created by the first one).
    log = client.post("/api/transformations", json=body(
        "Customer count log", "customer_log", "SELECT count(*) AS n FROM raw.shop_customers",
        mode="append")).json()
    assert run_now(client, log["id"])["status"] == "succeeded"
    assert run_now(client, log["id"])["status"] == "succeeded"
    assert stack.trino("SELECT count(*), max(n) FROM lakehouse.mart.customer_log") == "2,3"

    # Merge by key: no duplicates, changed rows are replaced, no staging table is left.
    merged = client.post("/api/transformations", json=body(
        "Upper names", "upper_names", "SELECT id, upper(name) AS name FROM raw.shop_customers",
        mode="merge", keys=["id"])).json()
    first = run_now(client, merged["id"])
    assert first["status"] == "succeeded" and first["tables"] == {"mart.upper_names": 3}
    changed = body("Upper names", "upper_names",
                   "SELECT id, upper(name) || '!' AS name FROM raw.shop_customers WHERE id < 3 "
                   "UNION ALL SELECT 9, 'NEW'", mode="merge", keys=["id"])
    assert client.put(f"/api/transformations/{merged['id']}", json=changed).status_code == 200
    assert run_now(client, merged["id"])["status"] == "succeeded"
    assert stack.trino("SELECT listagg(name, ',') WITHIN GROUP (ORDER BY id) "
                       "FROM lakehouse.mart.upper_names") == "AN!,BINH!,CHI,NEW"
    assert "_pc_stage" not in stack.trino("SHOW TABLES FROM lakehouse.mart")

    # A key that is not unique fails before the table is touched.
    dup = changed | {"sql": "SELECT 1 AS id, 'a' AS name UNION ALL SELECT 1, 'b'"}
    assert client.put(f"/api/transformations/{merged['id']}", json=dup).status_code == 200
    failed = run_now(client, merged["id"])
    assert failed["status"] == "failed" and "more than one row" in failed["error"], failed
    assert stack.trino("SELECT count(*) FROM lakehouse.mart.upper_names") == "4"
    assert "_pc_stage" not in stack.trino("SHOW TABLES FROM lakehouse.mart")

    # A mistake in the query is reported at its own line, and nothing else is written.
    oops = client.post("/api/transformations", json=body(
        "Oops", "oops", "SELECT\n  nope\nFROM raw.shop_customers")).json()
    failed = run_now(client, oops["id"])
    assert failed["status"] == "failed" and "(line 2, column 3)" in failed["error"], failed
    assert "oops" not in stack.trino("SHOW TABLES FROM lakehouse.mart")

    # The query is wrapped, so it cannot add statements that change other tables.
    sneaky = client.put(f"/api/transformations/{oops['id']}", json=body(
        "Oops", "oops", "SELECT 1 AS id; DROP TABLE lakehouse.mart.names"))
    assert sneaky.status_code == 200
    assert run_now(client, oops["id"])["status"] == "failed"
    assert stack.trino("SELECT count(*) FROM lakehouse.mart.names") == "3"

    # Results are ordinary tables: the SQL editor reads them, and run history is kept.
    result = client.post("/api/sql/query", json={
        "sql": "SELECT name FROM mart.names ORDER BY id"}).json()
    assert result["rows"] == [["An"], ["Binh"], ["Chi"]]
    listed = client.get("/api/transformations").json()
    assert {t["name"]: t["lastRun"]["status"] for t in listed} == {
        "Customer count log": "succeeded", "Names": "succeeded", "Oops": "failed",
        "Upper names": "failed"}
    assert client.delete(f"/api/transformations/{log['id']}").status_code == 204
    assert stack.trino("SELECT count(*) FROM lakehouse.mart.customer_log") == "2"  # table stays
