"""REST API source: settings, a real local HTTP API with paging and auth, and loading (D-029)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.sources.restapi import RestApiSource, endpoints
from pipecrate.worker import _hints

from app_helpers import app_parts  # noqa: F401 - fixture

TOKEN = "tok-123456789"
ORDERS = [{"id": 1, "total": 12.5, "items": [{"sku": "A"}], "updated_at": "2026-11-01T08:00:00Z"},
          {"id": 2, "total": 3, "items": [], "updated_at": "2026-11-02T08:00:00Z"},
          {"id": 3, "total": 7, "items": [], "updated_at": "2026-11-03T08:00:00Z"}]
CUSTOMERS = [{"id": "c1", "name": "Lan"}, {"id": "c2", "name": "Minh"}]


class Api(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802 - http.server naming
        url = urlsplit(self.path)
        if url.path == "/v1/orders":
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                return self.reply(401, {"error": "unauthorized"})
            page = int(parse_qs(url.query).get("page", ["1"])[0])
            base = f"http://127.0.0.1:{self.server.server_port}/v1/orders"
            body = {"data": ORDERS[:2] if page == 1 else ORDERS[2:],
                    "next": f"{base}?page=2" if page == 1 else None}
            return self.reply(200, body)
        if url.path == "/v1/customers":
            return self.reply(200, CUSTOMERS)
        return self.reply(404, {"error": "not found"})

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def api():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def config(base, **changes):
    return {"baseUrl": base, "auth": "Bearer token", "keyName": "", "username": "",
            "endpoints": "orders: /v1/orders\ncustomers: /v1/customers", "dataPath": "",
            **changes}


def test_endpoint_lines():
    assert endpoints("orders: /v1/orders\n# a note\n\n/v2/customers?active=1\nLine Items: items") \
        == [("orders", "/v1/orders"), ("customers", "/v2/customers?active=1"),
            ("line_items", "items")]
    for text, problem in (("", "at least one"), ("1st: /a", "start the table name"),
                          ("a: /x\na: /y", "used twice"), ("a: http://evil/x", "enter a path")):
        with pytest.raises(ConfigError) as caught:
            endpoints(text)
        assert problem in caught.value.fields["endpoints"]


def test_settings_are_checked(app_parts):
    _, _, settings = app_parts
    source = RestApiSource()
    parsed, secret = source.parse(config("https://api.example.com/"), {"token": TOKEN}, None,
                                  settings)
    assert parsed["baseUrl"] == "https://api.example.com" and secret == {"token": TOKEN}
    assert source.target(parsed) == "api.example.com · 2 endpoints"
    assert source.parse(parsed, None, secret, settings)[1] == secret  # kept when left blank
    assert source.parse(config("https://x.io", auth="None"), None, None, settings)[1] is None
    bad = [(config("ftp://x.io"), {"token": TOKEN}, "baseUrl"),
           (config("https://user:pw@x.io"), {"token": TOKEN}, "baseUrl"),
           (config("https://x.io"), None, "token"),
           (config("https://x.io", auth="API key in a header"), {"token": TOKEN}, "keyName"),
           (config("https://x.io", auth="Basic"), {"token": TOKEN}, "username"),
           (config("https://x.io", dataPath="data; drop"), {"token": TOKEN}, "dataPath"),
           (config("https://x.io", auth="OAuth"), {"token": TOKEN}, "auth")]
    for bad_config, bad_secret, field in bad:
        with pytest.raises(ConfigError) as caught:
            source.parse(bad_config, bad_secret, None, settings)
        assert field in caught.value.fields, field


def test_testing_and_discovery_read_the_first_page(api):
    source = RestApiSource()
    result = source.test(config(api), {"token": TOKEN}, None)
    assert result.ok and "Read 2 records" in result.checks[0].detail
    refused = source.test(config(api), {"token": "wrong-token"}, None)
    assert not refused.ok and "HTTP 401" in refused.checks[0].detail
    assert "wrong-token" not in refused.checks[0].detail

    found = source.discover(config(api), {"token": TOKEN}, None)
    assert found["schema"] == "api"
    orders, customers = found["tables"]
    assert {c["name"]: c["type"] for c in orders["columns"]} == {
        "id": "BIGINT", "total": "DOUBLE", "items": "JSON", "updated_at": "TIMESTAMP"}
    assert (orders["primaryKey"], orders["suggestedCursor"], orders["suggestedMode"]) == (
        ["id"], "updated_at", "merge")
    assert (customers["name"], customers["suggestedMode"]) == ("customers", "full")


def test_runs_read_every_page(api):
    import dlt

    os.environ["RUNTIME__DLTHUB_TELEMETRY"] = "false"
    tables = [{"name": "orders", "mode": "merge", "cursor": "updated_at"},
              {"name": "customers", "mode": "full", "cursor": None}]
    with tempfile.TemporaryDirectory() as tmp, \
            RestApiSource().extract(config(api), {"token": TOKEN}, "api", tables) as source:
        for table in tables:  # the hints the worker applies (cursor, write disposition)
            source.resources[table["name"]].apply_hints(**_hints(table, "", lakehouse=False))
        pipeline = dlt.pipeline(pipeline_name="rest_test", pipelines_dir=f"{tmp}/p",
                                dataset_name="d", destination=dlt.destinations.filesystem(
                                    bucket_url=Path(tmp, "out").as_uri()))
        pipeline.run(source, loader_file_format="jsonl", schema=dlt.Schema("rest_test"))
        counts = pipeline.last_trace.last_normalize_info.row_counts
        assert (counts["orders"], counts["customers"]) == (3, 2)
        assert not [t for t in counts if "__" in t]  # `items` stays one JSON column
        # Upsert tables carry `id` as their key, which the merge needs.
        assert pipeline.default_schema.get_table("orders")["columns"]["id"]["primary_key"]
    with pytest.raises(Exception, match="listed in this source"), RestApiSource().extract(
            config(api), {"token": TOKEN}, "api", [{"name": "nope", "mode": "full"}]):
        pass
