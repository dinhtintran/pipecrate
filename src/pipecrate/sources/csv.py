"""One UTF-8 CSV file kept with the source, encrypted in the metadata database."""

from __future__ import annotations

import csv
import io
import itertools
import re

from pipecrate.connectors import ConfigError, Field
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError
from pipecrate.sources.snapshot import SnapshotSource

MAX_FILE_BYTES = 5 * 1024 * 1024
DELIMITERS = {"Comma": ",", "Semicolon": ";", "Tab": "\t"}


class CsvSource(SnapshotSource):
    strict_rows = True  # a CSV row with a wrong cell count usually means broken quoting
    id = "csv"
    title = "CSV Upload"
    description = "Upload a UTF-8 CSV with a header row. Sync it as a table."
    name_placeholder = "Orders file"
    schema = "file"
    fields = (
        Field("file", "CSV file", kind="file", required=True, secret=True,
              accept=".csv,text/csv", max_bytes=MAX_FILE_BYTES,
              help="UTF-8, up to 5 MiB. The first row contains the column names."),
        Field("delimiter", "Delimiter", kind="select", default="Comma",
              options=tuple(DELIMITERS)),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        delimiter = config.get("delimiter", "Comma")
        if not isinstance(delimiter, str) or delimiter not in DELIMITERS:
            raise ConfigError({"delimiter": "Choose Comma, Semicolon, or Tab."})
        supplied = secret or {}
        content = supplied if "file" in supplied else stored_secret or {}
        raw, name = content.get("file"), content.get("fileName")
        if not isinstance(raw, str) or not raw:
            raise ConfigError({"file": "Choose a CSV file."})
        if not isinstance(name, str) or not re.fullmatch(r"[^/\\\x00-\x1f\x7f]{1,255}", name):
            raise ConfigError({"file": "Use a file name between 1 and 255 characters."})
        parsed = {"delimiter": delimiter, "fileName": name}
        stored = {"file": raw, "fileName": name}
        # Reject invalid replacements before changing the saved file.
        try:
            self.read(parsed, stored)
        except SourceReadError as exc:
            raise ConfigError({"file": str(exc)}) from None
        return parsed, stored

    def target(self, config: dict) -> str:
        return config["fileName"]

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return []  # Reader errors contain positions and counts, never cell values.

    def values(self, config: dict, secret: dict | None, schema: str, title: str,
               limit: int | None) -> list[list[str]]:
        raw = (secret or {}).get("file", "")
        try:
            if len(raw) > MAX_FILE_BYTES or len(raw.encode("utf-8")) > MAX_FILE_BYTES:
                raise SourceReadError("The CSV file exceeds 5 MiB.")
        except UnicodeEncodeError:
            raise SourceReadError("Save the CSV file as UTF-8.") from None
        if "\x00" in raw:
            raise SourceReadError("The CSV contains a NUL character. Save the file as UTF-8.")
        stream = io.StringIO(raw.removeprefix("\ufeff"), newline="")
        reader = csv.reader(stream, delimiter=DELIMITERS[config["delimiter"]], strict=True)
        try:
            return list(itertools.islice(reader, limit)) if limit else list(reader)
        except csv.Error:
            raise SourceReadError(f"Invalid CSV near line {reader.line_num}. "
                                  "Check quoting and field sizes.") from None
