"""The lakehouse: settings, catalog setup, the destination type, and Trino merges."""

from __future__ import annotations

import pytest

from pipecrate import lakehouse
from pipecrate.connectors import ConfigError
from pipecrate.db import Database, Destination
from pipecrate.destinations import catalog
from pipecrate.destinations.lakehouse import LakehouseDestination, ensure_default
from pipecrate.lakehouse import LakehouseError, Merge, ensure_warehouse, merge_staged
from pipecrate.settings import Settings, SettingsError
from pipecrate.worker import _hints

BASE = {"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://"}
LAKE = {"RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181/",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "access", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "secret",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"}


@pytest.fixture
def settings():
    return Settings.from_env({**BASE, **LAKE})


def test_lakehouse_settings():
    assert Settings.from_env(BASE).lakehouse is None
    lake = Settings.from_env({**BASE, **LAKE}).lakehouse
    assert (lake.catalog_url, lake.warehouse, lake.location) == (
        "http://lakekeeper:8181", "lakehouse", "s3://lakehouse/warehouse")
    with pytest.raises(SettingsError, match="RUNTIME_LAKEHOUSE_S3_SECRET_KEY"):
        Settings.from_env({**BASE, **LAKE, "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": ""})
    with pytest.raises(SettingsError, match="TRINO_URL must be an http"):
        Settings.from_env({**BASE, **LAKE, "RUNTIME_LAKEHOUSE_TRINO_URL": "trino:8080"})
    with pytest.raises(SettingsError, match="BUCKET"):
        Settings.from_env({**BASE, **LAKE, "RUNTIME_LAKEHOUSE_BUCKET": "Bad_Bucket"})


def test_destination_type_is_offered_only_with_a_lakehouse(settings):
    types = {t["id"]: t for t in catalog(Settings.from_env(BASE))["types"]}
    assert types["lakehouse"]["available"] is False and types["postgres"]["available"]
    assert {t["id"]: t for t in catalog(settings)["types"]}["lakehouse"]["available"]
    lake = LakehouseDestination()
    with pytest.raises(ConfigError, match="no lakehouse"):
        lake.parse({}, None, None, Settings.from_env(BASE))
    assert lake.parse({}, None, None, settings) == ({"schema": "raw"}, None)
    with pytest.raises(ConfigError) as caught:
        lake.parse({"schema": "Bad-Name"}, None, None, settings)
    assert "lowercase" in caught.value.fields["schema"]
    assert lake.secrets({}, None, settings) == ["secret"]


def test_default_destination_is_created_once(tmp_path, settings):
    db = Database(f"sqlite:///{tmp_path / 'rt.db'}")
    db.migrate()
    assert ensure_default(db, Settings.from_env(BASE)) is False
    assert ensure_default(db, settings) is True
    assert ensure_default(db, settings) is False
    with db.session() as session:
        [row] = session.query(Destination).all()
        assert (row.name, row.type, row.config, row.secret) == (
            "Lakehouse", "lakehouse", {"schema": "raw"}, None)


def fake_catalog(monkeypatch, bootstrapped=True, warehouses=(), create_status=201):
    calls: list[tuple[str, str]] = []

    def call(method, url, body=None):
        path = url.split("/management/v1")[1]
        calls.append((method, path))
        if path == "/info":
            return 200, {"bootstrapped": bootstrapped}
        if path == "/bootstrap":
            return 204, None
        if method == "GET":
            return 200, {"warehouses": [{"name": w} for w in warehouses]}
        assert body["storage-profile"]["sts-enabled"] is False
        assert body["storage-credential"]["aws-secret-access-key"] == "secret"
        return create_status, {"error": "nope"}

    monkeypatch.setattr(lakehouse, "_call", call)
    return calls


def test_warehouse_setup_is_idempotent(monkeypatch, settings):
    calls = fake_catalog(monkeypatch, bootstrapped=False)
    assert ensure_warehouse(settings.lakehouse) is True
    assert calls == [("GET", "/info"), ("POST", "/bootstrap"), ("GET", "/warehouse"),
                     ("POST", "/warehouse")]
    calls = fake_catalog(monkeypatch, warehouses=["lakehouse"])
    assert ensure_warehouse(settings.lakehouse) is False
    assert calls == [("GET", "/info"), ("GET", "/warehouse")]
    fake_catalog(monkeypatch, create_status=400)
    with pytest.raises(LakehouseError, match="Could not create the warehouse"):
        ensure_warehouse(settings.lakehouse)


class FakeTrino:
    def __init__(self, staged: int, target_columns: list[str], staging_columns: list[str]):
        self.staged, self.sql = staged, []
        self.cols = {"shop_customers": target_columns, "_pc_stage_shop_customers": staging_columns}

    def execute(self, sql: str):
        self.sql.append(" ".join(sql.split()))
        return [(self.staged,)] if sql.startswith("SELECT count(*)") else []

    def columns(self, schema, table):
        return [(c, "varchar") for c in self.cols[table]]


def test_merge_adds_new_columns_merges_by_key_and_empties_staging():
    trino = FakeTrino(2, ["id", "name"], ["id", "name", "city"])
    merged = merge_staged(trino, "raw", Merge("shop_customers", ["id"], "updated_at"), False)
    assert merged == 2
    statements = trino.sql
    assert statements[1].startswith('CREATE TABLE IF NOT EXISTS lakehouse."raw"."shop_customers"')
    assert statements[2] == 'ALTER TABLE lakehouse."raw"."shop_customers" ADD COLUMN "city" varchar'
    merge = statements[3]
    assert 'PARTITION BY "id" ORDER BY "updated_at" DESC' in merge
    assert 'ON t."id" = s."id"' in merge
    assert 'UPDATE SET "id" = s."id", "name" = s."name", "city" = s."city"' in merge
    assert statements[4] == 'DELETE FROM lakehouse."raw"."_pc_stage_shop_customers"'


def test_merge_with_nothing_staged_and_full_reload():
    trino = FakeTrino(0, ["id"], ["id"])
    assert merge_staged(trino, "raw", Merge("shop_customers", ["id"], "u"), True) == 0
    assert trino.sql == ['DROP TABLE IF EXISTS lakehouse."raw"."shop_customers"',
                         'SELECT count(*) FROM lakehouse."raw"."_pc_stage_shop_customers"']


def test_load_hints_per_destination():
    upsert = {"name": "customers", "mode": "merge", "cursor": "updated_at"}
    lake = _hints(upsert, "shop_", lakehouse=True)
    assert (lake["table_name"], lake["write_disposition"], lake["table_format"]) == (
        "_pc_stage_shop_customers", "append", "iceberg")
    assert lake["incremental"].cursor_path == "updated_at"
    pg = _hints(upsert, "shop_", lakehouse=False)
    assert (pg["table_name"], pg["write_disposition"]) == ("shop_customers", "merge")
    assert "table_format" not in pg
    full = _hints({"name": "events", "mode": "full", "cursor": None}, "", lakehouse=True)
    assert full == {"table_name": "events", "write_disposition": "replace",
                    "table_format": "iceberg"}
