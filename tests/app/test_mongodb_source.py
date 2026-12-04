"""MongoDB source: settings, BSON values, discovery and incremental reads (D-029)."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest
from bson import Decimal128, ObjectId

from pipecrate.connectors import ConfigError
from pipecrate.sources import catalog
from pipecrate.sources.mongodb import MongoSource, _hosts, plain

from app_helpers import app_parts  # noqa: F401 - fixture

URI = "mongodb+srv://reader:s%40cret-pass@cluster0.example.net/?retryWrites=true"
T1 = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
T2 = dt.datetime(2026, 11, 2, tzinfo=dt.UTC)
T3 = dt.datetime(2026, 11, 3, tzinfo=dt.UTC)


class FakeCollection:
    def __init__(self, name, docs):
        self.name, self.docs, self.queries = name, docs, []

    def find(self, query=None, limit=0, batch_size=None):
        self.queries.append(query)
        found = [d for d in self.docs if _matches(d, query or {})]
        return found[:limit] if limit else found


def _matches(doc, query):
    for field, condition in query.items():
        if doc.get(field) is None or doc[field] < condition["$gte"]:
            return False
    return True


class FakeDb:
    def __init__(self, collections):
        self.collections = collections

    def __getitem__(self, name):
        return self.collections[name]

    def list_collection_names(self, filter=None):
        return [*self.collections, "system.views"]


class FakeClient:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __getitem__(self, name):
        return self.db

    def server_info(self):
        return {"version": "7.0.14"}

    def close(self):
        pass


def test_settings_are_checked_and_the_password_is_masked(app_parts):
    _, _, settings = app_parts
    source = MongoSource()
    config, secret = source.parse({"database": " shop "}, {"uri": URI}, None, settings)
    assert config == {"database": "shop"} and secret == {"uri": URI}
    assert source.secrets(config, secret, settings) == [URI, "s@cret-pass"]
    assert _hosts(URI) == "cluster0.example.net"
    assert _hosts("mongodb://a:1,b:2/db") == "a:1,b:2"
    # Editing other settings keeps the saved connection string.
    assert source.parse({"database": "shop"}, None, secret, settings)[1] == secret
    for bad_config, bad_secret, field in (({"database": "a/b"}, {"uri": URI}, "database"),
                                          ({"database": "shop"}, {"uri": "http://x"}, "uri"),
                                          ({"database": "shop"}, None, "uri")):
        with pytest.raises(ConfigError) as caught:
            source.parse(bad_config, bad_secret, None, settings)
        assert field in caught.value.fields
    [entry] = [t for t in catalog(settings)["types"] if t["id"] == "mongodb"]
    assert entry["available"] and [f["name"] for f in entry["fields"]] == ["uri", "database"]


def test_bson_values_become_plain_values():
    oid = ObjectId("65f0c0ffee0000000000abcd")
    assert plain({"_id": oid, "price": Decimal128("12.50"), "tags": [oid], "raw": b"\x01\x02",
                  "at": T1}) == {"_id": str(oid), "price": Decimal("12.50"), "tags": [str(oid)],
                                 "raw": "0102", "at": T1}


def test_discovery_samples_fields_and_suggests_a_cursor(monkeypatch):
    orders = FakeCollection("orders", [
        {"_id": ObjectId(), "total": 12.5, "items": [{"sku": "A"}], "updated_at": T1},
        {"_id": ObjectId(), "total": 3, "note": None, "paid": True, "updated_at": T2}])
    events = FakeCollection("events", [{"_id": ObjectId(), "kind": "view"}])
    monkeypatch.setattr(MongoSource, "client", lambda self, secret: FakeClient(
        FakeDb({"orders": orders, "events": events})))
    found = MongoSource().discover({"database": "shop"}, {"uri": URI}, None)
    assert found["schemas"] == ["shop"] and found["schema"] == "shop"
    by_name = {t["name"]: t for t in found["tables"]}
    assert list(by_name) == ["events", "orders"]  # system collections are hidden
    assert {c["name"]: c["type"] for c in by_name["orders"]["columns"]} == {
        "_id": "VARCHAR", "total": "DOUBLE", "items": "JSON", "updated_at": "TIMESTAMP",
        "note": "VARCHAR", "paid": "BOOLEAN"}
    assert by_name["orders"]["primaryKey"] == ["_id"]
    assert (by_name["orders"]["suggestedCursor"], by_name["orders"]["suggestedMode"]) == (
        "updated_at", "merge")
    assert by_name["events"]["suggestedMode"] == "full"
    test = MongoSource().test({"database": "shop"}, {"uri": URI}, None)
    assert test.ok and "MongoDB 7.0.14" in test.checks[0].detail


def test_incremental_runs_push_the_cursor_into_the_query(monkeypatch):
    import dlt

    os.environ["RUNTIME__DLTHUB_TELEMETRY"] = "false"
    orders = FakeCollection("orders", [
        {"_id": ObjectId(), "n": 1, "items": [{"sku": "A"}], "updated_at": T1},
        {"_id": ObjectId(), "n": 2, "items": [], "updated_at": T2}])
    monkeypatch.setattr(MongoSource, "client", lambda self, secret: FakeClient(
        FakeDb({"orders": orders})))
    table = {"name": "orders", "mode": "merge", "cursor": "updated_at"}
    counts = []
    with tempfile.TemporaryDirectory() as tmp:
        for _ in range(2):
            with MongoSource().extract({"database": "shop"}, {"uri": URI}, "shop",
                                       [table]) as source:
                source.resources["orders"].apply_hints(
                    incremental=dlt.sources.incremental("updated_at"), write_disposition="append")
                pipeline = dlt.pipeline(
                    pipeline_name="mongo_test", pipelines_dir=f"{tmp}/p", dataset_name="d",
                    destination=dlt.destinations.filesystem(bucket_url=Path(tmp, "out").as_uri()))
                # Like the worker: a schema of its own (it must not undo the nesting setting).
                pipeline.run(source, loader_file_format="jsonl", schema=dlt.Schema("mongo_test"))
                row_counts = pipeline.last_trace.last_normalize_info.row_counts
                counts.append(row_counts.get("orders", 0))
                assert not [t for t in row_counts if "__" in t]  # arrays stay in one column
            orders.docs.append({"_id": ObjectId(), "n": 3, "updated_at": T3})
    assert orders.queries == [{}, {"updated_at": {"$gte": T2}}]
    assert counts == [2, 1]  # the second run reads from the last value and loads only n=3
