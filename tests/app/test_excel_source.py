"""Excel Upload: reading .xlsx sheets as snapshot tables, and refusing bad workbooks."""

from __future__ import annotations

import base64
import datetime as dt
import io
import zipfile

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.sources import SourceReadError
from pipecrate.sources.excel import ExcelSource, cell_text

from app_helpers import app_parts, setup  # noqa: F401 - fixtures


def workbook(sheets: dict[str, list[list]]) -> str:
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return base64.b64encode(buffer.getvalue()).decode()


ORDERS = [["Mã đơn", "Ngày", "Số lượng", "Giá", None],
          ["001", dt.datetime(2026, 11, 2), 3, 145000.0, None],
          ["002", dt.datetime(2026, 11, 3, 14, 30), 1, 99.5],
          [None, None, None, None],
          ["003", dt.date(2026, 11, 4), True, None]]


def test_cells_become_text():
    assert [cell_text(v) for v in (None, 3, 3.0, 2.5, True, dt.datetime(2026, 1, 2),
                                    dt.datetime(2026, 1, 2, 9, 5), dt.date(2026, 1, 2), "x")] == [
        "", "3", "3", "2.5", "true", "2026-01-02", "2026-01-02 09:05:00", "2026-01-02", "x"]


def test_every_sheet_is_a_table(setup):
    client, _, _, _, _ = setup
    body = {"name": "Orders workbook", "type": "excel", "config": {},
            "secret": {"file": workbook({"Ghi chú": [["a"]], "Đơn hàng": ORDERS}),
                       "fileName": "orders.xlsx"}}
    created = client.post("/api/sources", json=body)
    assert created.status_code == 201, created.text
    source = created.json()
    assert source["test"]["ok"] and source["target"] == "orders.xlsx"
    assert "145000" not in created.text  # the file never comes back

    found = client.get(f"/api/connections/sources/{source['id']}/discover").json()
    assert [(t["name"], t["title"]) for t in found["tables"]] == [
        ("ghi_chu", "Ghi chú"), ("don_hang", "Đơn hàng")]
    orders = found["tables"][1]
    assert [c["name"] for c in orders["columns"]] == ["ma_don", "ngay", "so_luong", "gia"]

    excel = ExcelSource()
    table = {"name": "don_hang", "mode": "full",
             "options": {"startCell": "A1", "types": "auto", "dates": "dmy"}}
    with excel.extract({"fileName": "orders.xlsx"}, {"file": body["secret"]["file"]}, "file",
                       [table]) as extracted:
        rows = list(extracted.resources["don_hang"])
    assert rows == [
        {"ma_don": "001", "ngay": dt.datetime(2026, 11, 2), "so_luong": "3", "gia": 145000.0},
        {"ma_don": "002", "ngay": dt.datetime(2026, 11, 3, 14, 30), "so_luong": "1",
         "gia": 99.5},
        {"ma_don": "003", "ngay": dt.datetime(2026, 11, 4), "so_luong": "true", "gia": None},
    ]


def test_bad_workbooks_and_names_are_refused(app_parts):
    _, _, settings = app_parts
    excel = ExcelSource()
    file = workbook({"First": [["id"], [1]]})
    config, stored = excel.parse({"sheet": "old setting"}, {"file": file, "fileName": "a.xlsx"},
                                 None, settings)
    assert config == {"fileName": "a.xlsx"}  # sheets are tables now; the old field is dropped
    assert excel.parse({}, None, stored, settings)[1] == stored  # the saved file is kept
    for bad in ("not base64!", base64.b64encode(b"plain text").decode()):
        with pytest.raises(ConfigError) as caught:
            excel.parse({}, {"file": bad, "fileName": "a.xlsx"}, None, settings)
        assert "workbook" in caught.value.fields["file"] or ".xlsx" in caught.value.fields["file"]
    with pytest.raises(ConfigError):
        excel.parse({}, {"file": file, "fileName": "../etc/passwd"}, None, settings)


def test_workbooks_that_unpack_too_large_are_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive, \
            archive.open("xl/worksheets/sheet1.xml", "w") as part:
        chunk = b"0" * (1024 * 1024)
        for _ in range(101):  # 101 MiB of zeros, a few hundred KiB compressed
            part.write(chunk)
    raw = base64.b64encode(buffer.getvalue()).decode()
    with pytest.raises(SourceReadError, match="too large once unpacked"):
        ExcelSource().read({"sheet": ""}, {"file": raw})
