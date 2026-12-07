"""Upkeep of lakehouse tables: when it compacts and expires, and that it never fails a run."""

from __future__ import annotations

import logging

import pytest
import trino.exceptions as errors
from dlt.common.normalizers.naming.snake_case import NamingConvention

from pipecrate import maintenance
from pipecrate.maintenance import MIN_SMALL_FILES, tidy_tables
from pipecrate.settings import Settings, SettingsError
from pipecrate.worker import _upkeep

BASE = {"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
        "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "access", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "secret",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"}


def lake(**env):
    return Settings.from_env({**BASE, **env}).lakehouse


class FakeTrino:
    """Answers the metadata check per table with (small files, old snapshots); `fail` maps a
    table name to the exception its check raises."""

    def __init__(self, needs=None, fail=None):
        self.needs = needs or {}
        self.fail = fail or {}
        self.sql: list[str] = []
        self.cancelled = False

    def execute(self, sql: str):
        flat = " ".join(sql.split())
        self.sql.append(flat)
        if flat.startswith("SELECT (SELECT count(*)"):
            for table, exc in self.fail.items():
                if f'"{table}$files"' in flat:
                    raise exc
            for table, answer in self.needs.items():
                if f'"{table}$files"' in flat:
                    return [answer]
            return [(0, 0)]
        return []

    def cancel(self):
        self.cancelled = True

    def altered(self):
        return [s for s in self.sql if s.startswith("ALTER")]


def test_retention_setting():
    assert lake().retention_days == 7
    assert lake(RUNTIME_LAKEHOUSE_RETENTION_DAYS="30").retention_days == 30
    with pytest.raises(SettingsError, match="between 7 and 365"):
        lake(RUNTIME_LAKEHOUSE_RETENTION_DAYS="3")


def test_a_healthy_table_is_only_checked(caplog):
    trino = FakeTrino(needs={"orders": (MIN_SMALL_FILES - 1, 0)})
    with caplog.at_level(logging.INFO):
        tidy_tables(lake(), "raw", ["orders"], trino)
    assert trino.altered() == [] and "Upkeep" not in caplog.text
    check = trino.sql[0]
    assert 'lakehouse."raw"."orders$files"' in check and "file_size_in_bytes < 33554432" in check
    assert "INTERVAL '8' DAY" in check  # a day past the 7-day retention


def test_small_files_are_compacted(caplog):
    trino = FakeTrino(needs={"orders": (MIN_SMALL_FILES, 0)})
    with caplog.at_level(logging.INFO):
        tidy_tables(lake(), "raw", ["orders"], trino)
    assert trino.altered() == [
        """ALTER TABLE lakehouse."raw"."orders" EXECUTE optimize(file_size_threshold => '32MB')"""]
    assert f"compacted {MIN_SMALL_FILES} small files" in caplog.text


def test_old_snapshots_are_expired_with_the_configured_retention(caplog):
    trino = FakeTrino(needs={"orders": (0, 3)})
    with caplog.at_level(logging.INFO):
        tidy_tables(lake(RUNTIME_LAKEHOUSE_RETENTION_DAYS="14"), "raw", ["orders"], trino)
    assert "INTERVAL '15' DAY" in trino.sql[0]
    orders = 'ALTER TABLE lakehouse."raw"."orders" EXECUTE'
    assert trino.altered() == [
        f"{orders} expire_snapshots(retention_threshold => '14d')",
        f"{orders} remove_orphan_files(retention_threshold => '14d')"]
    assert "removed snapshots older than 14 days" in caplog.text


def test_failures_are_warnings_and_the_other_tables_still_get_upkeep(caplog):
    missing = errors.TrinoUserError({"message": "Table not found", "errorName": "TABLE_NOT_FOUND",
                                     "errorType": "USER_ERROR"})
    trino = FakeTrino(needs={"c": (MIN_SMALL_FILES, 0)},
                      fail={"a": missing, "b": OSError("connection reset")})
    with caplog.at_level(logging.INFO):
        tidy_tables(lake(), "raw", ["c", "b", "a", "c"], trino)  # sorted, each once
    assert len([s for s in trino.sql if s.startswith("SELECT")]) == 3
    assert trino.altered() == [
        """ALTER TABLE lakehouse."raw"."c" EXECUTE optimize(file_size_threshold => '32MB')"""]
    assert "Upkeep of raw.b failed: connection reset" in caplog.text
    assert "raw.a" not in caplog.text  # not written yet: nothing to say


def test_a_cancelled_run_stops_the_statement_and_stops():
    class Stop(BaseException):
        pass

    trino = FakeTrino(fail={"a": Stop()})
    with pytest.raises(Stop):
        tidy_tables(lake(), "raw", ["a", "b"], trino)
    assert trino.cancelled and len(trino.sql) == 1


def test_a_connection_run_tidies_its_tables_and_upsert_staging(monkeypatch):
    seen = {}
    monkeypatch.setattr(maintenance, "tidy_tables",
                        lambda lake_, schema, tables: seen.update(schema=schema, tables=tables))
    tables = [{"name": "Orders", "mode": "merge"}, {"name": "events", "mode": "append"},
              {"name": "products", "mode": "full"}]
    _upkeep(lake(), "raw", NamingConvention(), tables, "shop_")
    assert seen == {"schema": "raw", "tables": ["shop_orders", "_pc_stage_shop_orders",
                                                "shop_events", "shop_products"]}
