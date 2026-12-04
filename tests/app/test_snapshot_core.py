"""The shared spreadsheet-like core: start cell, header, typing and Update by key."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from pathlib import Path

import pytest

from pipecrate.sources import SourceReadError
from pipecrate.sources.snapshot import (
    SnapshotSource,
    cell_position,
    detect,
    header_row,
    read_snapshot,
    table_names,
)
from pipecrate.worker import _hints

SHEET = [["Doanh thu tháng 11", "", ""],
         ["", "", ""],
         ["", "Mã", "Ngày", "Số tiền"],
         ["", "001", "02/11/2026", "1,250,000"],
         ["", "002", "03/11/2026 14:30", "980.5"],
         ["", "", "", ""],
         ["", "003", "2026-11-04", "75"]]


class FakeSheet(SnapshotSource):
    id = "fake"
    title = "Fake"

    def tabs(self, config, secret, schema):
        return table_names(["Tháng 11"])

    def values(self, config, secret, schema, title, limit):
        return SHEET[:limit] if limit else SHEET


class HoleSheet(FakeSheet):
    def values(self, config, secret, schema, title, limit):
        return [["Mã", "Tên"], ["001", "a"], ["", "b"]]


def test_cells_and_tab_names():
    assert [cell_position(c) for c in ("A1", "B3", "AA10", " c2 ")] == [
        (0, 0), (2, 1), (9, 26), (1, 2)]
    for bad in ("A0", "1A", "ABCD1", "A-1"):
        with pytest.raises(SourceReadError):
            cell_position(bad)
    assert table_names(["Đơn hàng", "Don hang", "", "2026"]) == [
        ("don_hang", "Đơn hàng"), ("don_hang_2", "Don hang"), ("sheet_3", ""),
        ("column_2026", "2026")]
    assert header_row(SHEET) == 0 and header_row([[], ["", "x"]]) == 1


def test_a_start_cell_skips_title_rows_and_columns():
    data = read_snapshot(SHEET, start=cell_position("B3"))
    assert data.columns == ["ma", "ngay", "so_tien"]
    assert [row[0] for row in data.rows] == ["001", "002", "003"]  # the empty row is skipped
    with pytest.raises(SourceReadError, match="row 2\\) is empty"):
        read_snapshot(SHEET, start=(1, 0))
    with pytest.raises(SourceReadError, match="Row 2 has 3 cells"):  # a value with no header
        read_snapshot([["a"], ["1", "", "x"]])
    assert read_snapshot([["a", "b"], ["1"]]).rows == [["1"]]  # short rows are fine
    with pytest.raises(SourceReadError):
        read_snapshot([["a", "b"], ["1"]], strict_rows=True)


def test_types_are_detected_per_column():
    data = read_snapshot(SHEET, start=(2, 1))
    assert detect(data) == {"ma": "text", "ngay": "timestamp", "so_tien": "double"}
    plain = read_snapshot([["n", "d", "code", "mixed"], ["1,234", "02/11/2026", "7", "1"],
                           ["-5", "15/11/2026", "08", "x"]])
    assert detect(plain) == {"n": "bigint", "d": "date", "code": "text", "mixed": "text"}
    month_first = read_snapshot([["d"], ["02/11/2026"], ["12/25/2026"]])
    assert detect(month_first, "mdy") == {"d": "date"}
    assert detect(month_first, "dmy") == {"d": "text"}  # 12/25 is no day-first date


def test_runs_type_values_and_key_the_table():
    import dlt

    os.environ["RUNTIME__DLTHUB_TELEMETRY"] = "false"
    table = {"name": "thang_11", "mode": "merge", "cursor": None, "key": ["ma"],
             "options": {"startCell": "B3", "types": "auto", "dates": "dmy"}}
    with FakeSheet().extract({}, None, "file", [table]) as source:
        rows = list(source.resources["thang_11"])
    assert rows == [
        {"ma": "001", "ngay": dt.datetime(2026, 11, 2), "so_tien": 1250000.0},
        {"ma": "002", "ngay": dt.datetime(2026, 11, 3, 14, 30), "so_tien": 980.5},
        {"ma": "003", "ngay": dt.datetime(2026, 11, 4), "so_tien": 75.0},
    ]
    with tempfile.TemporaryDirectory() as tmp, \
            FakeSheet().extract({}, None, "file", [table]) as source:
        hints = _hints(table, "", lakehouse=False)
        assert "incremental" not in hints  # merge by key needs no cursor
        source.resources["thang_11"].apply_hints(**{**hints, "write_disposition": "append"})
        pipeline = dlt.pipeline(pipeline_name="sheet_test", pipelines_dir=f"{tmp}/p",
                                dataset_name="d", destination=dlt.destinations.filesystem(
                                    bucket_url=Path(tmp, "out").as_uri()))
        pipeline.run(source, loader_file_format="jsonl", schema=dlt.Schema("sheet_test"))
        columns = pipeline.default_schema.get_table("thang_11")["columns"]
        assert columns["ma"]["primary_key"] and columns["so_tien"]["data_type"] == "double"

    assert not columns["ma"]["nullable"] and columns["so_tien"]["nullable"]
    with pytest.raises(SourceReadError, match="data row 2 has no value in key column ma"), \
            HoleSheet().extract({}, None, "file", [{**table, "options": {}}]):
        pass
    wrong = {**table, "key": ["order_id"]}
    with pytest.raises(SourceReadError, match="no column named order_id"), \
            FakeSheet().extract({}, None, "file", [wrong]):
        pass


def test_discovery_suggests_the_header_row():
    found = FakeSheet().discover({}, None, None)
    [table] = found["tables"]
    assert (table["name"], table["title"], table["startCell"]) == ("thang_11", "Tháng 11", "A1")
    assert table["supportedModes"] == ["full", "merge"] and table["keyed"]
