"""End-to-end: PostgreSQL tables into the lakehouse (Iceberg via Lakekeeper on SeaweedFS),
then read back through Trino.

Run with: uv run pytest -m integration -k lakehouse_sync
"""

import json
import time

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
NAMES = ("SELECT listagg(name, ',') WITHIN GROUP (ORDER BY id) "
         "FROM lakehouse.raw.shop_customers")


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path)
    stack.up()
    stack.psql("CREATE DATABASE shop", db="postgres")
    yield stack
    stack.destroy()


def trino(stack: Stack, sql: str) -> str:
    result = stack.compose("exec", "-T", "trino", "trino", "--user", "pipecrate",
                           "--output-format", "CSV_UNQUOTED",
                           "--execute", sql)
    return result.stdout.strip()


def run_once(client: httpx.Client, connection_id: int, full_reload: bool = False) -> dict:
    started = client.post(f"/api/connections/{connection_id}/runs",
                          json={"fullReload": full_reload})
    assert started.status_code == 201, started.text
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{started.json()['id']}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(1)
    raise AssertionError(f"run did not finish: {run}")


def test_load_into_the_lakehouse_and_query_with_trino(stack):
    stack.psql("""
        CREATE TABLE customers (id int PRIMARY KEY, name text,
                                updated_at timestamptz NOT NULL DEFAULT now());
        INSERT INTO customers VALUES (1, 'An', now() - interval '2 days'),
                                     (2, 'Binh', now() - interval '1 day');
        CREATE TABLE events (id int, kind text);
        INSERT INTO events VALUES (1, 'view'), (2, 'buy');
        CREATE TABLE logs (id int, msg text, created_at timestamptz NOT NULL);
        INSERT INTO logs VALUES (1, 'a', now() - interval '1 day');""", db="shop")
    env = stack.env
    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=60)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200

    # The lakehouse destination exists from the first start and passes its checks.
    [lake] = [d for d in client.get("/api/destinations").json() if d["type"] == "lakehouse"]
    assert lake["name"] == "Lakehouse" and lake["target"] == "Lakehouse · schema raw"
    tested = client.post(f"/api/destinations/{lake['id']}/test").json()["test"]
    assert tested["ok"], tested

    shop = client.post("/api/sources", json={
        "name": "Shop", "type": "postgres",
        "config": {"host": "postgres", "port": 5432, "database": "shop", "username": "pipecrate",
                   "sslmode": "disable"},
        "secret": {"password": env["POSTGRES_PASSWORD"]}}).json()
    connection = client.post("/api/connections", json={
        "name": "Shop to lakehouse", "sourceId": shop["id"], "destinationId": lake["id"],
        "config": {"schema": "public", "tablePrefix": "shop_", "tables": [
            {"name": "customers", "mode": "merge", "cursor": "updated_at"},
            {"name": "events", "mode": "full"},
            {"name": "logs", "mode": "append", "cursor": "created_at"}]}}).json()

    first = run_once(client, connection["id"])
    assert first["status"] == "succeeded", first
    assert first["tables"] == {"shop_customers": 2, "shop_events": 2, "shop_logs": 1}
    assert env["S3_SECRET_KEY"] not in first["log"]
    assert trino(stack, NAMES) == "An,Binh"

    # Incremental: upsert merges by key; append adds only new rows.
    stack.psql("""
        UPDATE customers SET name = 'Binh 2', updated_at = now() WHERE id = 2;
        INSERT INTO customers VALUES (3, 'Chi', now());
        INSERT INTO logs VALUES (2, 'b', now());""", db="shop")
    second = run_once(client, connection["id"])
    assert second["status"] == "succeeded", second
    assert second["tables"] == {"shop_customers": 2, "shop_events": 2, "shop_logs": 1}
    assert trino(stack, NAMES) == "An,Binh 2,Chi"
    assert trino(stack, "SELECT count(*) FROM lakehouse.raw.shop_logs") == "2"

    # A column added in the source reaches the merged table.
    stack.psql("ALTER TABLE customers ADD COLUMN city text; "
               "UPDATE customers SET city = 'HCM', updated_at = now() WHERE id = 1;", db="shop")
    third = run_once(client, connection["id"])
    assert third["status"] == "succeeded", third
    assert third["tables"]["shop_customers"] == 1
    assert trino(stack, "SELECT id, city FROM lakehouse.raw.shop_customers WHERE city IS NOT NULL"
                 ) == "1,HCM"
    assert trino(stack, 'SELECT count(*) FROM lakehouse.raw."_pc_stage_shop_customers"') == "0"

    # Full reload loads everything again, without duplicates.
    reload = run_once(client, connection["id"], full_reload=True)
    assert reload["status"] == "succeeded", reload
    assert reload["tables"] == {"shop_customers": 3, "shop_events": 2, "shop_logs": 2}
    assert trino(stack, "SELECT count(*) FROM lakehouse.raw.shop_customers") == "3"

    # SQL editor: browse without internal tables, query, and read-only enforcement by Trino.
    tree = client.get("/api/sql/schema").json()
    [raw] = [s for s in tree["schemas"] if s["name"] == "raw"]
    assert sorted(t["name"] for t in raw["tables"]) == ["shop_customers", "shop_events",
                                                         "shop_logs"]
    result = client.post("/api/sql/query", json={
        "sql": "SELECT id, name, city FROM shop_customers ORDER BY id;", "schema": "raw"}).json()
    assert [c["name"] for c in result["columns"]] == ["id", "name", "city"]
    assert result["rows"] == [[1, "An", "HCM"], [2, "Binh 2", None], [3, "Chi", None]]
    limited = client.post("/api/sql/query", json={
        "sql": "SELECT * FROM UNNEST(sequence(1, 50))", "limit": 10}).json()
    assert limited["rowCount"] == 10 and limited["truncated"] is True
    bad = client.post("/api/sql/query", json={"sql": "SELECT\n  nope FROM shop_customers",
                                              "schema": "raw"})
    assert bad.status_code == 400 and bad.json()["detail"]["line"] == 2
    for statement in ("DROP TABLE raw.shop_events", "INSERT INTO raw.shop_events VALUES (9, 'x')"):
        denied = client.post("/api/sql/query", json={"sql": statement})
        assert denied.status_code == 400, denied.text
        assert "read-only" in denied.json()["detail"]["message"]
    assert trino(stack, "SELECT count(*) FROM lakehouse.raw.shop_events") == "2"
    saved = client.post("/api/queries", json={"name": "Customers", "schema": "raw",
                                              "sql": "SELECT * FROM shop_customers"})
    assert saved.status_code == 201


def test_csv_upload_replaces_lakehouse_snapshot(stack):
    with httpx.Client(base_url=stack.url, headers=HEADERS, timeout=60) as client:
        assert client.post("/api/auth/login", json={
            "username": "admin",
            "password": stack.env["PIPECRATE_ADMIN_PASSWORD"],
        }).status_code == 200
        [lake] = [d for d in client.get("/api/destinations").json() if d["type"] == "lakehouse"]
        body = {"name": "Warehouse CSV", "type": "csv", "config": {"delimiter": "Semicolon"},
                "secret": {"file": "Code;Tên hàng\n001;Cà phê\n002;Trà\n",
                           "fileName": "warehouse.csv"}}
        created = client.post("/api/sources", json=body)
        assert created.status_code == 201, created.text
        assert created.json()["test"]["ok"]
        source_id = created.json()["id"]
        discovered = client.get(f"/api/connections/sources/{source_id}/discover").json()
        [table] = discovered["tables"]
        assert table["supportedModes"] == ["full", "merge"]  # Replace or Update by key (D-028)
        connection = client.post("/api/connections", json={
            "name": "CSV to lakehouse", "sourceId": source_id, "destinationId": lake["id"],
            "config": {"schema": discovered["schema"], "tablePrefix": "warehouse_",
                       "tables": [{"name": table["name"], "mode": "full"}]},
        })
        assert connection.status_code == 201, connection.text
        connection_id = connection.json()["id"]
        run = run_once(client, connection_id)
        assert run["status"] == "succeeded" and run["tables"] == {"warehouse_data": 2}, run
        query = "SELECT code, ten_hang FROM lakehouse.raw.warehouse_data ORDER BY code"
        assert trino(stack, query) == "001,Cà phê\n002,Trà"

        body["secret"]["file"] = "Code;Tên hàng\n003;Bánh\n"
        updated = client.put(f"/api/sources/{source_id}", json=body)
        assert updated.status_code == 200 and updated.json()["test"]["ok"], updated.text
        run = run_once(client, connection_id)
        assert run["status"] == "succeeded" and run["tables"] == {"warehouse_data": 1}, run
        assert trino(stack, query) == "003,Bánh"

        body["secret"]["file"] = "Code;Tên hàng\n"
        updated = client.put(f"/api/sources/{source_id}", json=body)
        assert updated.status_code == 200 and updated.json()["test"]["ok"], updated.text
        run = run_once(client, connection_id)
        assert run["status"] == "succeeded" and run["tables"] == {"warehouse_data": 0}, run
        assert trino(stack, "SELECT count(*) FROM lakehouse.raw.warehouse_data") == "0"


def read_parquet(stack, table):
    reader = """
import io
import json
import sys
from contextlib import closing

from botocore.session import get_session
from pyarrow import parquet

from pipecrate.settings import Settings

lake = Settings.from_env().lakehouse
client = get_session().create_client("s3", endpoint_url=lake.s3_endpoint,
                                     region_name=lake.s3_region,
                                     aws_access_key_id=lake.s3_access_key,
                                     aws_secret_access_key=lake.s3_secret_key)
with closing(client):
    prefix = "exports/qa/raw/" + sys.argv[1] + "/"
    keys = [item["Key"] for item in client.list_objects_v2(
        Bucket=lake.bucket, Prefix=prefix).get("Contents", []) if item["Key"].endswith(".parquet")]
    rows = []
    for key in keys:
        content = client.get_object(Bucket=lake.bucket, Key=key)["Body"].read()
        rows.extend(parquet.read_table(io.BytesIO(content), columns=["id"]).to_pylist())
    print(json.dumps(sorted(row["id"] for row in rows)))
"""
    return json.loads(stack.compose("exec", "-T", "pipecrate", "python", "-c", reader, table)
                      .stdout.strip())


def test_s3_parquet_replaces_files_and_restores_append_cursor(stack):
    stack.psql("""CREATE TABLE events (id int PRIMARY KEY, updated_at timestamptz NOT NULL);
                  INSERT INTO events VALUES (1, now() - interval '1 day');""", db="shop")
    with httpx.Client(base_url=stack.url, headers=HEADERS, timeout=60) as client:
        assert client.post("/api/auth/login", json={
            "username": "admin",
            "password": stack.env["PIPECRATE_ADMIN_PASSWORD"],
        }).status_code == 200
        created = client.post("/api/destinations", json={
            "name": "S3 export", "type": "s3",
            "config": {"bucket": "lakehouse", "prefix": "exports/qa",
                       "endpoint": "http://seaweedfs:8333"},
            "secret": {"accessKeyId": stack.env["S3_ACCESS_KEY"],
                       "secretAccessKey": stack.env["S3_SECRET_KEY"]},
        })
        assert created.status_code == 201, created.status_code
        dest_id = created.json()["id"]
        assert created.json()["test"]["ok"], created.json()["test"]
        assert stack.env["S3_SECRET_KEY"] not in created.text
        csv_body = {"name": "Orders CSV", "type": "csv", "config": {},
                    "secret": {"file": "id,name\n001,Ada\n002,Lin\n", "fileName": "orders.csv"}}
        csv = client.post("/api/sources", json=csv_body).json()
        snapshot = client.post("/api/connections", json={
            "name": "Orders snapshot", "sourceId": csv["id"], "destinationId": dest_id,
            "config": {"schema": "file", "tablePrefix": "orders_",
                       "tables": [{"name": "data", "mode": "full"}]},
        }).raise_for_status().json()
        result = run_once(client, snapshot["id"])
        assert result["status"] == "succeeded", result
        assert read_parquet(stack, "orders_data") == ["001", "002"]

        csv_body["secret"]["file"] = "id,name\n003,Kim\n"
        client.put(f"/api/sources/{csv['id']}", json=csv_body).raise_for_status()
        result = run_once(client, snapshot["id"])
        assert result["status"] == "succeeded", result
        assert read_parquet(stack, "orders_data") == ["003"]

        database = client.post("/api/sources", json={
            "name": "Shop DB", "type": "postgres",
            "config": {"host": "postgres", "port": 5432, "database": "shop",
                       "username": "pipecrate", "sslmode": "disable"},
            "secret": {"password": stack.env["POSTGRES_PASSWORD"]},
        }).raise_for_status().json()
        options = client.get("/api/connections/options").raise_for_status().json()["destinations"]
        [option] = [d for d in options if d["id"] == dest_id]
        assert option["supportedModes"] == ["full", "append"]
        append = {"name": "Events export", "sourceId": database["id"], "destinationId": dest_id,
                  "config": {"schema": "public", "tablePrefix": "shop_", "tables": [
                      {"name": "events", "mode": "merge", "cursor": "updated_at"}]}}
        rejected = client.post("/api/connections", json=append)
        assert rejected.status_code == 422 and "Amazon S3" in rejected.text
        append["config"]["tables"][0]["mode"] = "append"
        created = client.post("/api/connections", json=append).raise_for_status().json()
        result = run_once(client, created["id"])
        assert result["status"] == "succeeded", result
        stack.psql("INSERT INTO events VALUES (2, now());", db="shop")
        result = run_once(client, created["id"])
        assert result["status"] == "succeeded" and result["rowsLoaded"] == 1, result
        assert read_parquet(stack, "shop_events") == [1, 2]


def _put_s3_object(stack: Stack, key: str, content: str) -> None:
    writer = """
import sys
from contextlib import closing
from botocore.session import get_session
from pipecrate.settings import Settings

lake = Settings.from_env().lakehouse
client = get_session().create_client("s3", endpoint_url=lake.s3_endpoint,
                                     region_name=lake.s3_region,
                                     aws_access_key_id=lake.s3_access_key,
                                     aws_secret_access_key=lake.s3_secret_key)
with closing(client):
    client.put_object(Bucket="lakehouse", Key=sys.argv[1], Body=sys.argv[2].encode())
"""
    stack.compose("exec", "-T", "pipecrate", "python", "-c", writer, key, content)


def test_s3_files_source_discovers_and_increments_into_iceberg(stack):
    with httpx.Client(base_url=stack.url, headers=HEADERS, timeout=60) as client:
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": stack.env["PIPECRATE_ADMIN_PASSWORD"],
        }).status_code == 200
        [lake] = [d for d in client.get("/api/destinations").json()
                  if d["type"] == "lakehouse"]

        prefix = "imports/orders/"
        _put_s3_object(stack, prefix + "orders-1.csv", "id,total\n1,12.5\n2,4\n")
        source = client.post("/api/sources", json={
            "name": "Cloud orders", "type": "s3",
            "config": {"bucket": "lakehouse", "prefix": "imports",
                       "endpoint": "http://seaweedfs:8333"},
            "secret": {"accessKeyId": stack.env["S3_ACCESS_KEY"],
                       "secretAccessKey": stack.env["S3_SECRET_KEY"]},
        }).raise_for_status().json()
        assert source["test"]["ok"], source["test"]
        assert stack.env["S3_SECRET_KEY"] not in str(source)

        discovery = client.get(f"/api/connections/sources/{source['id']}/discover",
                               params={"schema": "orders/*.csv"})
        assert discovery.status_code == 200, discovery.text
        [table] = discovery.json()["tables"]
        assert (table["name"], table["incrementalFiles"], table["suggestedMode"]) == (
            "orders", True, "append")
        connection = client.post("/api/connections", json={
            "name": "Cloud files to Iceberg", "sourceId": source["id"],
            "destinationId": lake["id"],
            "config": {"schema": "orders/*.csv", "tablePrefix": "cloud_",
                       "tables": [{"name": "orders", "mode": "append", "cursor": None}]},
        })
        assert connection.status_code == 201, connection.text
        connection_id = connection.json()["id"]

        first = run_once(client, connection_id)
        assert first["status"] == "succeeded" and first["tables"] == {"cloud_orders": 2}, first
        assert trino(stack, "SELECT count(*) FROM lakehouse.raw.cloud_orders") == "2"

        time.sleep(2)
        _put_s3_object(stack, prefix + "orders-2.csv", "id,total\n3,9\n")
        second = run_once(client, connection_id)
        assert second["status"] == "succeeded" and second["tables"] == {"cloud_orders": 1}, second
        assert trino(stack, "SELECT count(*) FROM lakehouse.raw.cloud_orders") == "3"

        repeat = run_once(client, connection_id)
        assert repeat["status"] == "succeeded" and repeat["tables"] == {"cloud_orders": 0}, repeat
        assert trino(stack, "SELECT count(*) FROM lakehouse.raw.cloud_orders") == "3"

        reload = run_once(client, connection_id, full_reload=True)
        assert reload["status"] == "succeeded" and reload["tables"] == {"cloud_orders": 3}, reload
        assert trino(stack, "SELECT count(*) FROM lakehouse.raw.cloud_orders") == "3"
