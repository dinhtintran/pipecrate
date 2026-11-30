"""One Excel workbook (.xlsx) kept with the source, encrypted in the metadata database.

A spreadsheet-like source (snapshot.py): each sheet is a table, read whole each run.
The browser sends the file as base64. Workbooks are zip archives, so the sizes inside are
checked before opening one, and reading stops at the snapshot row limit.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import io
import re
import zipfile

from pipecrate.connectors import ConfigError, Field
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError
from pipecrate.sources.snapshot import SnapshotSource, table_names

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 100 * 1024 * 1024  # all parts of the workbook, uncompressed
MAX_PARTS = 2000
NO_SHEET = "No sheet named"


def cell_text(value) -> str:
    """A cell as text: whole numbers without ".0", dates in ISO form, blanks empty."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ") if value.time() != dt.time() else value.date().isoformat()
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    return str(value)


def _workbook(raw: str):
    from openpyxl import load_workbook

    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise SourceReadError("Choose an Excel workbook (.xlsx).") from None
    if len(data) > MAX_FILE_BYTES:
        raise SourceReadError("The workbook exceeds 5 MiB.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
            if len(parts) > MAX_PARTS or sum(p.file_size for p in parts) > MAX_UNPACKED_BYTES:
                raise SourceReadError("The workbook is too large once unpacked.")
        return load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except SourceReadError:
        raise
    except Exception:  # noqa: BLE001 - zip or openpyxl errors mean "not a readable .xlsx"
        raise SourceReadError("Cannot read the workbook. Save it as .xlsx (Excel 2007 or "
                              "newer) and try again.") from None


class ExcelSource(SnapshotSource):
    id = "excel"
    title = "Excel Upload"
    description = "Upload an .xlsx workbook. Each sheet becomes a table."
    name_placeholder = "Stock workbook"
    schema = "file"
    fields = (
        Field("file", "Excel file", kind="file", required=True, secret=True, encoding="base64",
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              max_bytes=MAX_FILE_BYTES,
              help="An .xlsx file up to 5 MiB. The first row contains the column names."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        supplied = secret or {}
        content = supplied if "file" in supplied else stored_secret or {}
        raw, name = content.get("file"), content.get("fileName")
        if not isinstance(raw, str) or not raw:
            raise ConfigError({"file": "Choose an Excel file."})
        if not isinstance(name, str) or not re.fullmatch(r"[^/\\\x00-\x1f\x7f]{1,255}", name):
            raise ConfigError({"file": "Use a file name between 1 and 255 characters."})
        parsed, stored = {"fileName": name}, {"file": raw, "fileName": name}
        try:  # refuse a bad replacement before the saved file changes
            self.read(parsed, stored)
        except SourceReadError as exc:
            raise ConfigError({"file": str(exc)}) from None
        return parsed, stored

    def target(self, config: dict) -> str:
        return config["fileName"]

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return []  # errors name rows and sheets, never cell values

    def tabs(self, config: dict, secret: dict | None, schema: str) -> list[tuple[str, str]]:
        book = _workbook((secret or {}).get("file", ""))
        try:
            return table_names(list(book.sheetnames))
        finally:
            book.close()

    def values(self, config: dict, secret: dict | None, schema: str, title: str,
               limit: int | None) -> list[list[str]]:
        book = _workbook((secret or {}).get("file", ""))
        try:
            if title not in book.sheetnames:
                raise SourceReadError(f"{NO_SHEET} {title!r} in the workbook any more.")
            rows = book[title].iter_rows(values_only=True, max_row=limit)
            # Trailing empty cells are common in Excel; drop them.
            return [_trim([cell_text(v) for v in row]) for row in rows]
        finally:
            book.close()


def _trim(row: list[str]) -> list[str]:
    while row and row[-1] == "":
        row.pop()
    return row
