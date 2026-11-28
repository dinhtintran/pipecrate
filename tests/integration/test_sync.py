"""End-to-end data movement: PostgreSQL and MySQL sources into the platform PostgreSQL.

Run with: uv run pytest -m integration -k sync
(needs Docker and network access; pulls mysql:8.4 for the MySQL source)
"""

import subprocess
import time

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
MYSQL_OVERRIDE = """services:
  mysql:
    image: mysql:8.4
    environment:
      MYSQL_ROOT_PASSWORD: root-pass-123
      MYSQL_DATABASE: shop
      MYSQL_USER: reader
      MYSQL_PASSWORD: reader-pass-123
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "127.0.0.1", "-uroot", "-proot-pass-123"]
      interval: 3s
      timeout: 5s
      retries: 60
"""


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path, extra_compose=MYSQL_OVERRIDE)
    stack.up()
    stack.psql("CREATE DATABASE shop", db="postgres")
    yield stack
    stack.destroy()


def mysql(stack: Stack, statement: str) -> str:
    result = subprocess.run([*stack.command, "exec", "-T", "mysql", "mysql", "-uroot",
                             "-proot-pass-123", "shop", "-e", statement],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def wait_for(client: httpx.Client, run_id: int, timeout: float = 180) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(1)
    raise AssertionError(f"run {run_id} did not finish: {run}")


def run_once(client, connection_id: int, full_reload: bool = False) -> dict:
    started = client.post(f"/api/connections/{connection_id}/runs",
                          json={"fullReload": full_reload})
    assert started.status_code == 201, started.text
    return wait_for(client, started.json()["id"])


def test_sync_postgres_and_mysql_into_the_warehouse(stack):
    base, env = stack.url, stack.env
    stack.psql("""
        CREATE TABLE customers (id int PRIMARY KEY, name text,
                                updated_at timestamptz NOT NULL DEFAULT now());
        INSERT INTO customers VALUES (1, 'An', now() - interval '2 days'),
                                     (2, 'Binh', now() - interval '1 day');
        CREATE TABLE events (id serial, kind text);
        INSERT INTO events (kind) VALUES ('view'), ('cart'), ('buy');""", db="shop")
    mysql(stack, """
        CREATE TABLE orders (id INT PRIMARY KEY, total DECIMAL(12,2),
                             updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO orders (id, total) VALUES (1, 150000.50), (2, 99000);""")

    client = httpx.Client(base_url=base, headers=HEADERS, timeout=30)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    warehouse = client.post("/api/destinations", json={
        "name": "Warehouse", "type": "postgres",
        "config": {"platform": True, "database": "analytics"}}).json()
    assert warehouse["test"]["ok"], warehouse

    # PostgreSQL source: discover, accept the suggestions, run.
    shop = client.post("/api/sources", json={
        "name": "Shop", "type": "postgres",
        "config": {"host": "postgres", "port": 5432, "database": "shop", "username": "pipecrate",
                   "sslmode": "disable"},
        "secret": {"password": env["POSTGRES_PASSWORD"]}}).json()
    assert shop["test"]["ok"], shop
    found = client.get(f"/api/sources/{shop['id']}/discover").json()
    suggestions = {t["name"]: (t["suggestedMode"], t["suggestedCursor"]) for t in found["tables"]}
    assert suggestions == {"customers": ("merge", "updated_at"), "events": ("full", None)}
    connection = client.post("/api/connections", json={
        "name": "Shop to warehouse", "sourceId": shop["id"], "destinationId": warehouse["id"],
        "config": {"schema": "public", "tablePrefix": "shop_", "tables": [
            {"name": n, "mode": m, "cursor": c} for n, (m, c) in suggestions.items()]}}).json()

    first = run_once(client, connection["id"])
    assert first["status"] == "succeeded", first
    assert first["tables"] == {"shop_customers": 2, "shop_events": 3}
    assert "Loaded 5 rows" in first["log"] and env["POSTGRES_PASSWORD"] not in first["log"]
    assert stack.psql("SELECT count(*) FROM raw.shop_customers") == "2"

    # Incremental: only the changed and the new customer are read; merge keeps one row each.
    stack.psql("""
        UPDATE customers SET name = 'Binh 2', updated_at = now() WHERE id = 2;
        INSERT INTO customers VALUES (3, 'Chi', now());""", db="shop")
    second = run_once(client, connection["id"])
    assert second["status"] == "succeeded", second
    assert second["tables"]["shop_customers"] == 2 and second["tables"]["shop_events"] == 3
    assert stack.psql("SELECT string_agg(name, ',' ORDER BY id) FROM raw.shop_customers",
               ) == "An,Binh 2,Chi"

    reload = run_once(client, connection["id"], full_reload=True)
    assert reload["status"] == "succeeded" and reload["fullReload"] is True
    assert reload["tables"]["shop_customers"] == 3

    # MySQL source over TLS.
    legacy = client.post("/api/sources", json={
        "name": "Legacy orders", "type": "mysql",
        "config": {"host": "mysql", "port": 3306, "database": "shop", "username": "reader",
                   "sslmode": "require"},
        "secret": {"password": "reader-pass-123"}}).json()
    assert legacy["test"]["ok"], legacy
    tables = client.get(f"/api/sources/{legacy['id']}/discover").json()["tables"]
    assert [(t["name"], t["suggestedMode"]) for t in tables] == [("orders", "merge")]
    orders = client.post("/api/connections", json={
        "name": "Legacy to warehouse", "sourceId": legacy["id"],
        "destinationId": warehouse["id"],
        "config": {"schema": "shop", "tablePrefix": "legacy_", "tables": [
            {"name": "orders", "mode": "merge", "cursor": "updated_at"}]}}).json()
    mysql_run = run_once(client, orders["id"])
    assert mysql_run["status"] == "succeeded", mysql_run
    assert stack.psql("SELECT sum(total)::text FROM raw.legacy_orders") == "249000.50"
    # The two connections share schema raw without touching each other's tables.
    assert stack.psql("SELECT count(*) FROM raw.shop_customers") == "3"

    # A broken table selection fails clearly, with the log kept.
    broken = client.post("/api/connections", json={
        "name": "Broken", "sourceId": shop["id"], "destinationId": warehouse["id"],
        "config": {"schema": "public", "tables": [{"name": "no_such_table", "mode": "full"}]}})
    failed = run_once(client, broken.json()["id"])
    assert failed["status"] == "failed" and failed["error"]
    assert "no_such_table" in failed["error"] + failed["log"]
    history = client.get(f"/api/runs?connection={connection['id']}").json()
    assert [r["status"] for r in history] == ["succeeded"] * 3
