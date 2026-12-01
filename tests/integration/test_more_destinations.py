"""End-to-end: an Excel upload loaded into ClickHouse and MySQL, replaced and updated by key
(D-031). Both servers run as extra containers on the platform network, for this test only.
Run with: uv run pytest -m integration -k more_destinations
"""

import time

import httpx
import pytest
from stack import Stack
from test_more_sources import run_once, workbook

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
PASSWORD = "loader-test-password"
EXTRA = """
services:
  clickhouse:
    image: clickhouse/clickhouse-server:25.8
    environment:
      CLICKHOUSE_USER: loader
      CLICKHOUSE_PASSWORD: %(password)s
      CLICKHOUSE_DB: analytics
      CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT: "1"
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://127.0.0.1:8123/ping"]
      interval: 3s
      retries: 40
  mysql:
    image: mysql:8.4
    environment:
      MYSQL_ROOT_PASSWORD: root-%(password)s
      MYSQL_USER: loader
      MYSQL_PASSWORD: %(password)s
      MYSQL_DATABASE: analytics
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "127.0.0.1", "-uroot", "-proot-%(password)s"]
      interval: 3s
      retries: 60
"""


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path, extra_compose=EXTRA % {"password": PASSWORD})
    stack.up()
    yield stack
    stack.destroy()


def mysql(stack: Stack, sql: str, user: str = "loader") -> str:
    password = PASSWORD if user == "loader" else f"root-{PASSWORD}"
    for _ in range(30):  # the server restarts once after its first initialisation
        result = stack.compose("exec", "-T", "mysql", "mysql", "-h", "127.0.0.1", f"-u{user}",
                               f"-p{password}", "-N", "-B", "-e", sql, check=False)
        if result.returncode == 0:
            return result.stdout.strip()
        time.sleep(2)
    raise AssertionError(result.stderr)


def clickhouse(stack: Stack, sql: str) -> str:
    return stack.compose("exec", "-T", "clickhouse", "clickhouse-client", "-u", "loader",
                         "--password", PASSWORD, "-q", sql).stdout.strip()


def test_excel_reaches_clickhouse_and_mysql_with_update_by_key(stack):
    mysql(stack, "CREATE DATABASE analytics_staging; "
                 "GRANT ALL ON analytics_staging.* TO 'loader'@'%';", user="root")
    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=120)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": stack.env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200

    destinations = {}
    for kind, config in (
        ("clickhouse", {"host": "clickhouse", "tls": "disable", "port": 9000,
                        "httpPort": 8123, "schema": "analytics", "username": "loader"}),
        ("mysql", {"host": "mysql", "port": 3306, "schema": "analytics", "username": "loader",
                   "sslmode": "disable"}),
    ):
        wrong = client.post("/api/destinations/test", json={
            "type": kind, "config": config, "secret": {"password": "wrong"}})
        assert wrong.status_code == 200 and not wrong.json()["ok"], wrong.text
        assert "Wrong username or password" in wrong.json()["checks"][0]["detail"]
        made = client.post("/api/destinations", json={
            "name": kind, "type": kind, "config": config, "secret": {"password": PASSWORD}})
        assert made.status_code == 201, made.text
        assert made.json()["test"]["ok"], made.json()["test"]
        destinations[kind] = made.json()["id"]

    excel_body = {"name": "Stock sheet", "type": "excel", "config": {},
                  "secret": {"file": workbook(), "fileName": "stock.xlsx"}}
    made = client.post("/api/sources", json=excel_body)
    assert made.status_code == 201, made.text
    excel_id = made.json()["id"]
    connections = {}
    for kind, destination_id in destinations.items():
        made = client.post("/api/connections", json={
            "name": f"Stock to {kind}", "sourceId": excel_id, "destinationId": destination_id,
            "config": {"schema": "file", "tablePrefix": "stock_", "tables": [
                {"name": "stock", "mode": "merge", "key": ["ma_hang"],
                 "options": {"startCell": "A1", "types": "auto", "dates": "dmy"}}]}})
        assert made.status_code == 201, made.text
        connections[kind] = made.json()["id"]
        run = run_once(client, connections[kind])
        assert run["status"] == "succeeded" and run["tables"] == {"stock_stock": 2}, (
            run["error"], run.get("log", "")[-3000:])
        assert PASSWORD not in run["log"]

    replaced = client.put(f"/api/sources/{excel_id}", json={
        **excel_body, "secret": {"file": workbook((("CF-250", 7), ("MA-01", 5), ("TE-100", 0))),
                                 "fileName": "stock.xlsx"}})
    assert replaced.status_code == 200, replaced.text
    for connection_id in connections.values():
        again = run_once(client, connection_id)
        assert again["status"] == "succeeded", (again["error"], again.get("log", "")[-3000:])

    expected = "CF-250\t7\nMA-01\t5\nTE-100\t0"  # updated by key, no duplicates
    assert clickhouse(stack, "SELECT ma_hang, ton_kho FROM analytics.stock_stock "
                             "ORDER BY 1") == expected
    assert clickhouse(stack, "SELECT type FROM system.columns WHERE database = 'analytics' "
                             "AND table = 'stock_stock' AND name = 'ton_kho'") == "Nullable(Int64)"
    assert mysql(stack, "SELECT ma_hang, ton_kho FROM analytics.stock_stock ORDER BY 1") == expected
    assert mysql(stack, "SELECT data_type FROM information_schema.columns WHERE table_schema = "
                        "'analytics' AND table_name = 'stock_stock' AND column_name = 'ton_kho'"
                 ) == "bigint"
