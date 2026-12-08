"""S3, GCS and ADLS filesystem sources: credentials, discovery and file readers (D-041)."""

import io
import os
from datetime import datetime

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.sources.cloud_storage import (
    AdlsFilesSource,
    GcsFilesSource,
    S3FilesSource,
    _pattern,
    _records,
)
from pipecrate.sources.google import TOKEN_URL

from app_helpers import app_parts  # noqa: F401 - fixture

KEY = {"client_email": "reader@my-project.iam.gserviceaccount.com", "private_key": "x",
       "token_uri": TOKEN_URL}
TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "66666666-7777-8888-9999-000000000000"


class FileItem(dict):
    def __init__(self, name: str, content: bytes):
        super().__init__(file_name=name, file_url=f"s3://bucket/{name}")
        self.content = content

    def open(self):
        return io.BytesIO(self.content)


class FilePage:
    def __init__(self, items):
        self.items = items

    def add_limit(self, _):
        return iter(self.items)


def test_pattern_requires_a_relative_supported_glob():
    assert _pattern("orders/*.CSV") == ("orders/*.CSV", "csv")
    assert _pattern("daily/2026-*/orders-*.parquet") == (
        "daily/2026-*/orders-*.parquet", "parquet")
    for pattern in ("", "/absolute/orders.csv", "../orders.csv", "orders/*.xls",
                    "orders/*.csv?x=1", "s3://bucket/orders/*.csv"):
        with pytest.raises(ValueError):
            _pattern(pattern)


def test_provider_credentials_and_targets(app_parts):
    _, _, settings = app_parts

    s3, secret = S3FilesSource().parse(
        {"bucket": "shop-data", "prefix": "incoming", "endpoint": "http://s3.local:8333"},
        {"accessKeyId": "access", "secretAccessKey": "secret"}, None, settings)
    assert S3FilesSource().target(s3) == "s3://shop-data/incoming"
    assert S3FilesSource().credentials(s3, secret) == {
        "aws_access_key_id": "access", "aws_secret_access_key": "secret",
        "aws_session_token": None, "region_name": "us-east-1",
        "endpoint_url": "http://s3.local:8333"}

    gcs, key = GcsFilesSource().parse({"bucket": "shop-data", "prefix": "incoming"}, None,
                                     KEY, settings)
    assert GcsFilesSource().target(gcs) == "gs://shop-data/incoming"
    assert GcsFilesSource().credentials(gcs, key) == {
        "project_id": "my-project", "client_email": KEY["client_email"], "private_key": "x"}

    adls, key = AdlsFilesSource().parse({"account": "mylake", "container": "incoming",
                                         "auth": "Service principal", "tenantId": TENANT,
                                         "clientId": CLIENT}, {"clientSecret": "secret"}, None,
                                        settings)
    assert "schema" not in adls
    assert AdlsFilesSource().target(adls) == "az://incoming · mylake"
    assert AdlsFilesSource().credentials(adls, key) == {
        "azure_storage_account_name": "mylake", "azure_tenant_id": TENANT,
        "azure_client_id": CLIENT, "azure_client_secret": "secret"}

    with pytest.raises(ConfigError):
        S3FilesSource().parse({"bucket": "BAD!"}, {"accessKeyId": "a",
                                                   "secretAccessKey": "b"}, None, settings)


def test_test_and_discovery_use_the_configured_file_listing(app_parts, monkeypatch):
    _, _, settings = app_parts
    source = S3FilesSource()
    config, secret = source.parse({"bucket": "shop-data"},
                                  {"accessKeyId": "access", "secretAccessKey": "secret"},
                                  None, settings)
    listing = [FileItem("orders/orders-1.csv", b"ID,Total\n1,12.5\n2,4\n")]
    monkeypatch.setattr(source, "_files", lambda *_args, **_kwargs: FilePage(listing))

    assert source.test(config, secret, settings).ok
    found = source.discover(config, secret, "orders/*.csv")
    assert found["schema"] == "orders/*.csv"
    [table] = found["tables"]
    assert table["name"] == "orders"
    assert {column["name"]: column["type"] for column in table["columns"]} == {
        "id": "BIGINT", "total": "DOUBLE"}
    assert table["suggestedMode"] == "append" and table["suggestedCursor"] is None
    assert table["incrementalFiles"] is True
    source.check_tables(config, secret, found["schema"], [
        {"name": "orders", "mode": "append", "cursor": None}])


def test_jsonl_and_excel_file_readers():
    jsonl = FileItem("events.jsonl", b'{"Order ID": 1, "meta": {"ok": true}}\n')
    assert list(_records(jsonl, "jsonl")) == [{"order_id": 1, "meta": {"ok": True}}]

    openpyxl = pytest.importorskip("openpyxl")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Order ID", "Placed at"])
    sheet.append([1, datetime(2026, 12, 7)])
    stream = io.BytesIO()
    workbook.save(stream)
    excel = FileItem("orders.xlsx", stream.getvalue())
    assert list(_records(excel, "xlsx")) == [
        {"order_id": 1, "placed_at": datetime(2026, 12, 7)}]


def test_filesystem_reader_tracks_modified_files_and_repeat_runs(tmp_path, monkeypatch):
    os.environ["RUNTIME__DLTHUB_TELEMETRY"] = "false"
    import dlt
    from dlt.common.runtime import run_context
    from dlt.sources.filesystem import filesystem

    dlt_home = tmp_path / "dlt-home"
    dlt_home.mkdir()
    monkeypatch.setattr(run_context, "global_dir", lambda: str(dlt_home))

    incoming = tmp_path / "incoming"
    (incoming / "orders").mkdir(parents=True)
    first = incoming / "orders" / "orders-1.csv"
    first.write_text("id,total\n1,12.5\n", encoding="utf-8")
    source_type = S3FilesSource()

    def local_files(_config, _secret, pattern, *, incremental=False):
        options = {}
        if incremental:
            options["incremental"] = dlt.sources.incremental(
                "modification_date", row_order="asc")
        return filesystem(bucket_url=incoming.as_uri(), file_glob=pattern, **options)

    monkeypatch.setattr(source_type, "_files", local_files)
    config = {"bucket": "ignored"}
    tables = [{"name": "orders", "mode": "append", "cursor": None}]
    pipeline = dlt.pipeline(
        pipeline_name="cloud_files_repeat",
        destination=dlt.destinations.filesystem(bucket_url=(tmp_path / "out").as_uri()),
        dataset_name="cloud_files", pipelines_dir=str(tmp_path / "state"))

    def run():
        with source_type.extract(config, None, "orders/*.csv", tables) as dlt_source:
            dlt_source.resources["orders"].apply_hints(write_disposition="append")
            pipeline.run(dlt_source, loader_file_format="jsonl", schema=dlt.Schema("cloud"))
            return dict(pipeline.last_trace.last_normalize_info.row_counts)

    assert run().get("orders") == 1
    second = incoming / "orders" / "orders-2.csv"
    second.write_text("id,total\n2,7.0\n", encoding="utf-8")
    os.utime(second, (first.stat().st_mtime + 5, first.stat().st_mtime + 5))
    assert run().get("orders") == 1
    assert run().get("orders", 0) == 0
