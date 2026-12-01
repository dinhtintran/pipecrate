"""End-to-end: SQL Server as a source (into the lakehouse) and as a destination (D-032).

Uses Microsoft's SQL Server Developer image, for tests only: the user accepted its EULA for
this purpose (ACCEPT_EULA=Y). It runs as an extra container on the platform network; on
Apple silicon it runs under amd64 emulation.
Run with: uv run pytest -m integration -k sqlserver
"""

import json

import httpx
import pytest
from stack import Stack
from test_more_sources import run_once

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
SA_PASSWORD = "Sa-Test-Pass-2026!"
LOADER_PASSWORD = "Wh-Secret-2026!"
READER_PASSWORD = "Rd-Secret-2026!"
EXTRA = """
services:
  mssql:
    image: mcr.microsoft.com/mssql/server:2022-latest
    platform: linux/amd64
    environment:
      ACCEPT_EULA: "Y"
      MSSQL_PID: Developer
      MSSQL_SA_PASSWORD: %(password)s
    healthcheck:
      test:
        - CMD-SHELL
        - >-
          /opt/mssql-tools18/bin/sqlcmd -S localhost -U sa
          -P "$$MSSQL_SA_PASSWORD" -C -Q 'SELECT 1' || exit 1
      interval: 5s
      retries: 60
"""


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path, extra_compose=EXTRA % {"password": json.dumps(SA_PASSWORD)})
    stack.up()
    yield stack
    stack.destroy()


def sql(stack: Stack, statement: str, database: str = "master") -> str:
    return stack.compose("exec", "-T", "mssql", "/opt/mssql-tools18/bin/sqlcmd", "-S",
                         "localhost", "-U", "sa", "-P", SA_PASSWORD, "-C", "-d", database,
                         "-h", "-1", "-W", "-s", ",", "-Q", "SET NOCOUNT ON; " + statement
                         ).stdout.strip()


def test_sql_server_source_and_destination(stack):
    sql(stack, f"""
        CREATE DATABASE shop; CREATE DATABASE wh;
        CREATE LOGIN reader WITH PASSWORD = '{READER_PASSWORD}';
        CREATE LOGIN loader WITH PASSWORD = '{LOADER_PASSWORD}';""")
    sql(stack, """
        CREATE TABLE dbo.orders (id int PRIMARY KEY, ten nvarchar(100) NOT NULL,
                                 total decimal(12, 2) NOT NULL, updated_at datetime2 NOT NULL);
        INSERT INTO dbo.orders VALUES (1, N'Cà phê sữa', 25000.00, '2026-11-01T08:00:00'),
                                      (2, N'Trà đá', 5000.00, '2026-11-02T08:00:00');
        CREATE USER reader FOR LOGIN reader; ALTER ROLE db_datareader ADD MEMBER reader;""",
        database="shop")
    sql(stack, "CREATE USER loader FOR LOGIN loader; "
               "GRANT CREATE TABLE, CREATE SCHEMA TO loader;", database="wh")

    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=120)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": stack.env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    source = client.post("/api/sources", json={
        "name": "Shop SQL Server", "type": "sqlserver",
        "config": {"host": "mssql", "port": 1433, "database": "shop", "username": "reader",
                   "sslmode": "request"},
        "secret": {"password": READER_PASSWORD}})
    assert source.status_code == 201, source.text
    assert source.json()["test"]["ok"], source.json()["test"]
    found = client.get(f"/api/connections/sources/{source.json()['id']}/discover",
                       params={"schema": "dbo"}).json()
    [orders] = found["tables"]
    assert orders["primaryKey"] == ["id"] and orders["suggestedCursor"] == "updated_at"

    destination = client.post("/api/destinations", json={
        "name": "Warehouse SQL Server", "type": "sqlserver",
        "config": {"host": "mssql", "port": 1433, "database": "wh", "schema": "raw",
                   "username": "loader", "sslmode": "request"},
        "secret": {"password": LOADER_PASSWORD}})
    assert destination.status_code == 201, destination.text
    assert destination.json()["test"]["ok"], destination.json()["test"]
    [lake] = [d for d in client.get("/api/destinations").json() if d["type"] == "lakehouse"]

    connections = []
    for name, destination_id in (("to lake", lake["id"]),
                                 ("to warehouse", destination.json()["id"])):
        made = client.post("/api/connections", json={
            "name": f"Orders {name}", "sourceId": source.json()["id"],
            "destinationId": destination_id,
            "config": {"schema": "dbo", "tablePrefix": "shop_", "tables": [
                {"name": "orders", "mode": "merge", "cursor": "updated_at"}]}})
        assert made.status_code == 201, made.text
        connections.append(made.json()["id"])
        run = run_once(client, connections[-1])
        assert run["status"] == "succeeded" and run["tables"] == {"shop_orders": 2}, (
            run["error"], run.get("log", "")[-3000:])
        assert READER_PASSWORD not in run["log"] and LOADER_PASSWORD not in run["log"]

    sql(stack, """
        UPDATE dbo.orders SET total = 27000.00, updated_at = '2026-11-03T08:00:00' WHERE id = 1;
        INSERT INTO dbo.orders VALUES (3, N'Bánh mì', 20000.00, '2026-11-04T08:00:00');""",
        database="shop")
    for connection_id in connections:
        again = run_once(client, connection_id)
        assert again["status"] == "succeeded" and again["tables"] == {"shop_orders": 2}, (
            again["error"], again.get("log", "")[-3000:])

    assert stack.trino("SELECT id, ten, CAST(total AS bigint) FROM lakehouse.raw.shop_orders "
                       "ORDER BY id") == ('1,Cà phê sữa,27000\n2,Trà đá,5000\n'
                                          '3,Bánh mì,20000')
    assert sql(stack, "SELECT id, ten, CAST(total AS bigint) FROM raw.shop_orders ORDER BY id",
               database="wh") == "1,Cà phê sữa,27000\n2,Trà đá,5000\n3,Bánh mì,20000"
    assert sql(stack, "SELECT DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = "
                      "'raw' AND TABLE_NAME = 'shop_orders' AND COLUMN_NAME = 'ten'",
               database="wh") == "nvarchar"
