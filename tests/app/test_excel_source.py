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


def test_an_excel_source_reads_a_sheet_through_the_api(setup):
    client, _, _, _, _ = setup
    body = {"name": "Orders workbook", "type": "excel", "config": {"sheet": "Orders"},
            "secret": {"file": workbook({"Notes": [["a"]], "Orders": ORDERS}),
                       "fileName": "orders.xlsx"}}
    created = client.post("/api/sources", json=body)
    assert created.status_code == 201, created.text
    source = created.json()
    assert source["test"]["ok"] and source["target"] == "orders.xlsx · Orders"
    assert "145000" not in created.text  # the file never comes back

    found = client.get(f"/api/connections/sources/{source['id']}/discover").json()
    [table] = found["tables"]
    assert [c["name"] for c in table["columns"]] == ["ma_don", "ngay", "so_luong", "gia"]
    assert table["supportedModes"] == ["full"]

    excel = ExcelSource()
    with excel.extract({"sheet": "Orders", "fileName": "orders.xlsx"},
                       {"file": body["secret"]["file"]}, "file",
                       [{"name": "data", "mode": "full"}]) as extracted:
        rows = list(extracted.resources["data"])
    assert rows == [
        {"ma_don": "001", "ngay": "2026-11-02", "so_luong": "3", "gia": "145000"},
        {"ma_don": "002", "ngay": "2026-11-03 14:30:00", "so_luong": "1", "gia": "99.5"},
        {"ma_don": "003", "ngay": "2026-11-04", "so_luong": "true"},
    ]


def test_the_first_sheet_is_the_default_and_bad_input_is_named(app_parts):
    _, _, settings = app_parts
    excel = ExcelSource()
    file = workbook({"First": [["id"], [1]], "Second": [["other"]]})
    config, stored = excel.parse({}, {"file": file, "fileName": "a.xlsx"}, None, settings)
    assert config == {"sheet": "", "fileName": "a.xlsx"}
    assert excel.read(config, stored).columns == ["id"]
    # Keeping the saved file while changing the sheet.
    kept, again = excel.parse({"sheet": "Second"}, None, stored, settings)
    assert again == stored and excel.read(kept, again).columns == ["other"]

    with pytest.raises(ConfigError) as caught:
        excel.parse({"sheet": "Missing"}, {"file": file, "fileName": "a.xlsx"}, None, settings)
    assert "No sheet named 'Missing'" in caught.value.fields["sheet"]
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
