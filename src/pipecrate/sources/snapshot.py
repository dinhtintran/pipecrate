"""Spreadsheet-like sources read whole each run: Google Sheets, CSV and Excel (D-028).

A source lists its tabs (each becomes a table) and returns a tab's cells as text. The rest
is shared here:
- the header row, found from a start cell (default A1; discovery suggests the first
  non-empty row), with names made SQL-safe ("Mã đơn" becomes ma_don);
- Replace, or Update by key (merge on the columns the user picks, no cursor needed);
- typing: every value as text, or numbers and dates detected per column, with dates read
  day first (31/12/2026) or month first (12/31/2026). ISO dates are always understood.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

from pipecrate.connectors import Check, TestResult
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError

MAX_COLUMNS = 256
MAX_ROWS = 100_000
SAMPLE_ROWS = 200
TABLE = "data"
CELL_RE = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
INT_RE = re.compile(r"^[+-]?(\d{1,18}|\d{1,3}(,\d{3}){1,5})$")
FLOAT_RE = re.compile(r"^[+-]?(\d+|\d{1,3}(,\d{3})+)?\.\d+$|^[+-]?\d+(\.\d+)?[eE][+-]?\d+$")
TIME_FORMATS = ("", " %H:%M", " %H:%M:%S")
LEADING_ZERO = re.compile(r"^[+-]?0\d+$")  # codes such as 001, not dates such as 02/11
ISO_DATE = ("%Y-%m-%d", "%Y/%m/%d")


@dataclass
class Snapshot:
    columns: list[str]
    rows: list[Sequence[str]]


def column_name(header: str, position: int) -> str:
    if not header.strip():
        raise SourceReadError(f"Column {position} needs a name in the header row.")
    text = unicodedata.normalize("NFKD", header.lower()).replace("đ", "d")
    ascii_text = text.encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    if not name:
        return f"column_{position}"
    return (name if name[0].isalpha() else f"column_{name}")[:63].rstrip("_")


def table_names(titles: list[str]) -> list[tuple[str, str]]:
    """(table name, tab title) for each tab, with unique SQL-safe names."""
    seen: set[str] = set()
    out = []
    for position, title in enumerate(titles, 1):
        base = column_name(title, position) if title.strip() else f"sheet_{position}"
        name, n = base, 2
        while name in seen:
            name, n = f"{base}_{n}", n + 1
        seen.add(name)
        out.append((name, title))
    return out


def cell_position(ref: str) -> tuple[int, int]:
    """'B3' -> (2, 1): zero-based row and column."""
    match = CELL_RE.match((ref or "A1").strip().upper())
    if not match:
        raise SourceReadError(f"Start cell {ref!r} is not a cell such as A1 or B3.")
    column = 0
    for letter in match[1]:
        column = column * 26 + ord(letter) - 64
    return int(match[2]) - 1, column - 1


def header_row(values: Sequence[Sequence[str]]) -> int:
    """The first row with any text: where the header usually is."""
    for index, row in enumerate(values):
        if any(str(cell).strip() for cell in row):
            return index
    return 0


def read_snapshot(values: Iterable[Sequence[str]], *, start: tuple[int, int] = (0, 0),
                  strict_rows: bool = False) -> Snapshot:
    """Header and rows from a start cell. Empty rows are skipped. Rows may be shorter than
    the header (missing cells are empty) unless strict_rows; a value outside the header's
    columns is an error rather than lost data."""
    first_row, first_column = start
    records = iter(values)
    for _ in range(first_row):
        next(records, None)
    header = [str(c) for c in next(records, ())][first_column:]
    while header and not header[-1].strip():
        header.pop()
    if not header:
        raise SourceReadError(f"The header row (row {first_row + 1}) is empty. "
                              "Check the start cell.")
    if len(header) > MAX_COLUMNS:
        raise SourceReadError(f"Use at most {MAX_COLUMNS} columns.")
    columns: list[str] = []
    for position, value in enumerate(header, 1):
        name = column_name(value, position)
        if name in columns:
            raise SourceReadError(f"Column {position} duplicates another column name. "
                                  "Use unique names in the header row.")
        columns.append(name)

    rows = []
    for number, row in enumerate(records, first_row + 2):
        cells = [str(c) for c in row][first_column:]
        if not any(c.strip() for c in cells):
            continue
        if len(cells) > len(columns):
            extra = next((i for i in range(len(columns), len(cells)) if cells[i].strip()), None)
            if extra is not None or strict_rows:
                raise SourceReadError(f"Row {number} has {len(cells)} cells. "
                                      f"The header has {len(columns)} columns.")
            cells = cells[:len(columns)]
        elif len(cells) < len(columns) and strict_rows:
            raise SourceReadError(f"Row {number} has {len(cells)} cells. "
                                  f"The header has {len(columns)} columns.")
        if len(rows) == MAX_ROWS:
            raise SourceReadError(f"Use at most {MAX_ROWS:,} data rows.")
        rows.append(cells)
    return Snapshot(columns, rows)


# -- types --------------------------------------------------------------------------------

def _date_formats(dates: str) -> list[str]:
    first = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y") if dates != "mdy" else \
        ("%m/%d/%Y", "%m-%d-%Y")
    return [f + t for f in (*ISO_DATE, *first) for t in TIME_FORMATS] + \
        [f"{d}T%H:%M:%S" for d in ISO_DATE] + [f"{d}T%H:%M" for d in ISO_DATE]


def _parse_time(text: str, formats: list[str]) -> dt.datetime | None:
    value = text.strip().removesuffix("Z")
    for fmt in formats:
        try:
            return dt.datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def detect(snapshot: Snapshot, dates: str = "dmy") -> dict[str, str]:
    """A dlt data type per column: bigint, double, date, timestamp, or text."""
    formats = _date_formats(dates)
    types: dict[str, str] = {}
    for index, name in enumerate(snapshot.columns):
        values = [row[index].strip() for row in snapshot.rows
                  if index < len(row) and row[index].strip()]
        if not values or any(LEADING_ZERO.match(v) for v in values):
            types[name] = "text"  # empty, or codes such as 001 that must keep their zeros
        elif all(INT_RE.match(v) for v in values):
            types[name] = "bigint"
        elif all(INT_RE.match(v) or FLOAT_RE.match(v) for v in values):
            types[name] = "double"
        else:
            parsed = [_parse_time(v, formats) for v in values]
            if all(parsed):
                whole_days = all(p.time() == dt.time() and len(v) <= 10
                                 for p, v in zip(parsed, values, strict=True))
                types[name] = "date" if whole_days else "timestamp"
            else:
                types[name] = "text"
    return types


def convert(value: str, kind: str, formats: list[str]):
    text = value.strip()
    if not text:
        return None
    if kind == "bigint":
        return int(text.replace(",", ""))
    if kind == "double":
        return float(text.replace(",", ""))
    if kind in ("date", "timestamp"):
        parsed = _parse_time(text, formats)
        return parsed.date() if kind == "date" else parsed
    return value


# -- the source base ------------------------------------------------------------------------

class SnapshotSource:
    id: str
    title: str
    schema: str = "file"
    sync_modes = ("full", "merge")
    strict_rows = False
    keyed = True  # the UI offers Update by key, a start cell and typing
    table_options = ("startCell", "types", "dates")

    def tabs(self, config: dict, secret: dict | None, schema: str) -> list[tuple[str, str]]:
        """(table name, tab title) of every tab the source has."""
        return [(TABLE, TABLE)]

    def values(self, config: dict, secret: dict | None, schema: str, title: str,
               limit: int | None) -> list[list[str]]:
        raise NotImplementedError

    def schema_of(self, config: dict, schema: str | None) -> str:
        return self.schema

    def read(self, config: dict, secret: dict | None) -> Snapshot:
        """The first tab from A1: used when saving the source and by its test."""
        [(_, title), *_] = self.tabs(config, secret, self.schema_of(config, None))
        return read_snapshot(self.values(config, secret, self.schema_of(config, None), title,
                                         None), strict_rows=self.strict_rows)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        try:
            data = self.read(config, secret)
        except SourceReadError as exc:
            return TestResult(False, [Check("read", "Read table", False, str(exc))])
        detail = f"{len(data.columns)} columns and {len(data.rows):,} data rows."
        return TestResult(True, [Check("read", "Read table", True, detail)])

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict:
        chosen = self.schema_of(config, schema)
        tables = []
        for name, title in self.tabs(config, secret, chosen):
            sample = self.values(config, secret, chosen, title, SAMPLE_ROWS)
            start = header_row(sample)
            problem = ""
            try:
                columns = read_snapshot(sample, start=(start, 0)).columns
            except SourceReadError as exc:
                columns, problem = [], str(exc)
            tables.append({
                "name": name, "title": title, "primaryKey": [], "suggestedMode": "full",
                "suggestedCursor": None, "supportedModes": list(self.sync_modes),
                "columns": [{"name": c, "type": "VARCHAR", "nullable": True} for c in columns],
                "startCell": f"A{start + 1}", "keyed": self.keyed, "problem": problem})
        return {"schemas": [chosen], "schema": chosen, "tables": tables}

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        import dlt

        chosen = self.schema_of(config, schema)
        titles = dict(self.tabs(config, secret, chosen))
        resources = []
        for table in tables:
            if table["name"] not in titles:
                raise SourceReadError(f"No tab {table['name']!r} in this source any more.")
            if table["mode"] not in self.sync_modes:
                raise SourceReadError(f"{self.title} supports Replace and Update by key.")
            resources.append(self._resource(dlt, config, secret, chosen, table,
                                            titles[table["name"]]))

        @dlt.source(name=self.id.replace("-", "_"))
        def source():
            return resources

        yield source()

    def _resource(self, dlt, config, secret, schema: str, table: dict, title: str):
        options = table.get("options") or {}
        data = read_snapshot(self.values(config, secret, schema, title, None),
                             start=cell_position(options.get("startCell") or "A1"),
                             strict_rows=self.strict_rows)
        key = list(table.get("key") or []) if table["mode"] == "merge" else []
        missing = [k for k in key if k not in data.columns]
        if missing:
            raise SourceReadError(f"{title}: no column named {', '.join(missing)} for the key. "
                                  f"Columns: {', '.join(data.columns[:20])}.")
        dates = options.get("dates", "dmy")
        types = detect(data, dates) if options.get("types") == "auto" else \
            dict.fromkeys(data.columns, "text")
        formats = _date_formats(dates)
        kinds = [types[c] for c in data.columns]
        # Key columns are never empty (ClickHouse refuses nullable sort keys, and a row
        # without a key cannot be updated by it).
        for position, number in ((data.columns.index(k), k) for k in key):
            empty = next((i for i, row in enumerate(data.rows)
                          if position >= len(row) or not row[position].strip()), None)
            if empty is not None:
                raise SourceReadError(f"{title}: data row {empty + 1} has no value in key "
                                      f"column {number}. Fill it in or choose another key.")

        @dlt.resource(name=table["name"], primary_key=key or None, max_table_nesting=0,
                      columns={c: {"data_type": types[c], "nullable": c not in key}
                               for c in data.columns})
        def records():
            if not data.rows:
                yield dlt.mark.materialize_table_schema()
            for row in data.rows:
                yield {c: convert(row[i] if i < len(row) else "", kinds[i], formats)
                       for i, c in enumerate(data.columns)}

        return records()
