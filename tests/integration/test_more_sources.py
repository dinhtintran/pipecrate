"""End-to-end: MongoDB, a REST API and an Excel upload loaded into the lakehouse (D-029).

MongoDB and the mock API run as extra containers on the platform network, for this test only.
Run with: uv run pytest -m integration -k more_sources
"""

import base64
import io
import json
import time

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
MONGO_PASSWORD = "mongo-test-password"
API_TOKEN = "api-test-token"
MOCK_API = r'''
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
ORDERS = [{"id": i, "total": i * 10, "updated_at": f"2026-11-0{i}T08:00:00Z",
           "lines": [{"sku": f"S{i}"}]} for i in range(1, 6)]
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/health":
            return self.reply(200, {"ok": True})
        if self.headers.get("Authorization") != "Bearer TOKEN":
            return self.reply(401, {"error": "unauthorized"})
        page = int(parse_qs(url.query).get("page", ["1"])[0])
        rows = ORDERS[(page - 1) * 2: page * 2]
        nxt = f"http://mockapi:8000/v1/orders?page={page + 1}" if page * 2 < len(ORDERS) else None
        return self.reply(200, {"data": rows, "next": nxt})
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *a):
        pass
ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
'''.replace("TOKEN", API_TOKEN)
EXTRA = """
services:
  mongo:
    image: mongo:7.0
    environment:
      MONGO_INITDB_ROOT_USERNAME: root
      MONGO_INITDB_ROOT_PASSWORD: %(password)s
    healthcheck:
      test: ["CMD", "mongosh", "--quiet", "--eval", "db.runCommand({ping: 1}).ok"]
      interval: 3s
      retries: 40
  mockapi:
    image: python:3.13-slim
    command: ["python", "-c", %(script)s]
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]
      interval: 3s
      retries: 40
"""


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path, extra_compose=EXTRA % {"password": MONGO_PASSWORD,
                                                   "script": json.dumps(MOCK_API)})
    stack.up()
    yield stack
    stack.destroy()


def mongo(stack: Stack, script: str) -> None:
    stack.compose("exec", "-T", "mongo", "mongosh", "--quiet", "-u", "root", "-p",
                  MONGO_PASSWORD, "--authenticationDatabase", "admin", "shop", "--eval", script)


def run_once(client: httpx.Client, connection_id: int) -> dict:
    started = client.post(f"/api/connections/{connection_id}/runs", json={})
    assert started.status_code == 201, started.text
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{started.json()['id']}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(1)
    raise AssertionError("the run did not finish")


def workbook(rows=(("CF-250", 12), ("TE-100", 0))) -> str:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Stock"
    for row in (["Mã hàng", "Tồn kho"], *rows):
        sheet.append(list(row))
    buffer = io.BytesIO()
    book.save(buffer)
    return base64.b64encode(buffer.getvalue()).decode()


def test_mongodb_rest_api_and_excel_reach_the_lakehouse(stack):
    mongo(stack, """db.orders.insertMany([
        {_id: 1, total: NumberDecimal("12.50"), items: [{sku: "A"}],
         updated_at: ISODate("2026-11-01T00:00:00Z")},
        {_id: 2, total: NumberDecimal("3.00"), items: [],
         updated_at: ISODate("2026-11-02T00:00:00Z")}])""")
    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=120)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": stack.env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    [lake] = [d for d in client.get("/api/destinations").json() if d["type"] == "lakehouse"]

    def source(body):
        made = client.post("/api/sources", json=body)
        assert made.status_code == 201, made.text
        assert made.json()["test"]["ok"], made.json()["test"]
        return made.json()["id"]

    def connection(name, source_id, schema, prefix, tables):
        made = client.post("/api/connections", json={
            "name": name, "sourceId": source_id, "destinationId": lake["id"],
            "config": {"schema": schema, "tablePrefix": prefix, "tables": tables}})
        assert made.status_code == 201, made.text
        return made.json()["id"]

    mongo_id = source({"name": "Shop Mongo", "type": "mongodb", "config": {"database": "shop"},
                       "secret": {"uri": f"mongodb://root:{MONGO_PASSWORD}@mongo:27017/"
                                         "?authSource=admin"}})
    found = client.get(f"/api/connections/sources/{mongo_id}/discover").json()
    [orders] = found["tables"]
    assert orders["suggestedCursor"] == "updated_at" and orders["primaryKey"] == ["_id"]
    mongo_conn = connection("Mongo orders", mongo_id, "shop", "mongo_", [
        {"name": "orders", "mode": "merge", "cursor": "updated_at"}])
    first = run_once(client, mongo_conn)
    assert first["status"] == "succeeded" and first["tables"] == {"mongo_orders": 2}, first
    assert MONGO_PASSWORD not in first["log"]

    mongo(stack, """db.orders.updateOne({_id: 2}, {$set: {total: NumberDecimal("4.00"),
                                         updated_at: ISODate("2026-11-03T00:00:00Z")}});
                    db.orders.insertOne({_id: 3, total: NumberDecimal("9.99"), items: [],
                                         updated_at: ISODate("2026-11-04T00:00:00Z")})""")
    second = run_once(client, mongo_conn)
    assert second["status"] == "succeeded" and second["tables"] == {"mongo_orders": 2}, second
    # Decimal128 keeps its precision (stored with scale 9); compare at cents.
    assert stack.trino("SELECT count(*), CAST(sum(total) AS DECIMAL(10, 2)) "
                       "FROM lakehouse.raw.mongo_orders") == "3,26.49"
    # Arrays stay in one JSON column (no child table).
    assert json.loads(stack.trino("SELECT items FROM lakehouse.raw.mongo_orders "
                                  "WHERE _id = 1")) == [{"sku": "A"}]
    assert "mongo_orders__items" not in stack.trino("SHOW TABLES FROM lakehouse.raw")

    api_id = source({"name": "Orders API", "type": "rest-api",
                     "config": {"baseUrl": "http://mockapi:8000", "auth": "Bearer token",
                                "endpoints": "orders: /v1/orders", "dataPath": "data"},
                     "secret": {"token": API_TOKEN}})
    api_conn = connection("API orders", api_id, "api", "api_", [
        {"name": "orders", "mode": "merge", "cursor": "updated_at"}])
    loaded = run_once(client, api_conn)
    assert loaded["status"] == "succeeded" and loaded["tables"] == {"api_orders": 5}, (
        loaded["error"], loaded.get("log", "")[-2000:])
    again = run_once(client, api_conn)
    assert again["status"] == "succeeded", again
    assert stack.trino("SELECT count(*) FROM lakehouse.raw.api_orders") == "5"  # no duplicates

    # Excel: each sheet is a table; Update by key with numbers detected.
    excel_body = {"name": "Stock sheet", "type": "excel", "config": {},
                  "secret": {"file": workbook(), "fileName": "stock.xlsx"}}
    excel_id = source(excel_body)
    tabs = client.get(f"/api/connections/sources/{excel_id}/discover").json()["tables"]
    assert [(t["name"], t["title"]) for t in tabs] == [("stock", "Stock")]
    excel_conn = connection("Stock", excel_id, "file", "stock_", [
        {"name": "stock", "mode": "merge", "key": ["ma_hang"],
         "options": {"startCell": "A1", "types": "auto", "dates": "dmy"}}])
    assert run_once(client, excel_conn)["status"] == "succeeded"
    stock = "SELECT ma_hang, ton_kho FROM lakehouse.raw.stock_stock ORDER BY 1"
    assert stack.trino(stock) == "CF-250,12\nTE-100,0"
    assert stack.trino("SELECT data_type FROM lakehouse.information_schema.columns WHERE "
                       "table_name = 'stock_stock' AND column_name = 'ton_kho'") == "bigint"
    replaced = client.put(f"/api/sources/{excel_id}", json={
        **excel_body, "secret": {"file": workbook((("CF-250", 7), ("MA-01", 5), ("TE-100", 0))),
                                 "fileName": "stock.xlsx"}})
    assert replaced.status_code == 200, replaced.text
    again = run_once(client, excel_conn)
    assert again["status"] == "succeeded", again
    assert stack.trino(stock) == "CF-250,7\nMA-01,5\nTE-100,0"  # updated by key, no duplicates
