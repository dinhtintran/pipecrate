"""Table discovery and dlt extraction shared by sources that read whole snapshots."""

from __future__ import annotations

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
TABLE = "data"


@dataclass
class Snapshot:
    columns: list[str]
    rows: list[Sequence[str]]


def _column(header: str, position: int) -> str:
    if not header.strip():
        raise SourceReadError(f"Column {position} needs a name in the header row.")
    text = unicodedata.normalize("NFKD", header.lower()).replace("đ", "d")
    ascii_text = text.encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    if not name:
        return f"column_{position}"
    return (name if name[0].isalpha() else f"column_{name}")[:63].rstrip("_")


def read_snapshot(values: Iterable[Sequence[str]], *, allow_short_rows: bool = False) -> Snapshot:
    records = iter(values)
    header = next(records, ())
    if not header:
        raise SourceReadError("The first row must contain column names.")
    if len(header) > MAX_COLUMNS:
        raise SourceReadError(f"Use at most {MAX_COLUMNS} columns.")
    columns = []
    for position, value in enumerate(header, 1):
        name = _column(value, position)
        if name in columns:
            raise SourceReadError(f"Column {position} duplicates another column name. "
                                  "Use unique names in the header row.")
        columns.append(name)

    rows = []
    for position, row in enumerate(records, 2):
        if not row:
            continue
        if len(row) > len(columns) or (len(row) < len(columns) and not allow_short_rows):
            raise SourceReadError(f"Row {position} has {len(row)} cells. "
                                  f"The header has {len(columns)} columns.")
        if len(rows) == MAX_ROWS:
            raise SourceReadError(f"Use at most {MAX_ROWS:,} data rows.")
        rows.append(row)
    return Snapshot(columns, rows)


class SnapshotSource:
    id: str
    schema: str
    sync_modes = ("full",)

    def read(self, config: dict, secret: dict | None) -> Snapshot:
        raise NotImplementedError

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        try:
            data = self.read(config, secret)
        except SourceReadError as exc:
            return TestResult(False, [Check("read", "Read table", False, str(exc))])
        detail = f"{len(data.columns)} columns and {len(data.rows):,} data rows."
        return TestResult(True, [Check("read", "Read table", True, detail)])

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict:
        data = self.read(config, secret)
        columns = [{"name": name, "type": "VARCHAR", "nullable": True}
                   for name in data.columns]
        return {
            "schemas": [self.schema], "schema": self.schema,
            "tables": [{"name": TABLE, "columns": columns, "primaryKey": [],
                        "suggestedMode": "full", "suggestedCursor": None,
                        "supportedModes": list(self.sync_modes)}],
        }

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        import dlt

        if schema != self.schema or len(tables) != 1 or tables[0]["name"] != TABLE:
            raise SourceReadError("Choose the data table from this source.")
        if tables[0]["mode"] not in self.sync_modes:
            raise SourceReadError("This source supports Replace only.")
        data = self.read(config, secret)

        @dlt.resource(name=TABLE, columns={name: {"data_type": "text", "nullable": True}
                                          for name in data.columns})
        def records():
            if not data.rows:
                yield dlt.mark.materialize_table_schema()
            for row in data.rows:
                yield dict(zip(data.columns, row, strict=False))

        @dlt.source(name=self.id.replace("-", "_"))
        def source():
            return records()

        yield source()
