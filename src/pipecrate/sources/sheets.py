"""Google Sheets through a customer-owned service account (D-028).

The source holds only the service account key, so one key serves every spreadsheet shared
with it. A connection names the spreadsheet (its URL or ID, stored as the connection's
schema) and each tab becomes a table, with the options of snapshot.py (start cell, Update
by key, number and date detection).

Requests use the read-only Sheets scope, Google's token endpoint (never the one in the key
file), timeouts, no redirects and a 5 MiB cap per response. Values are read unformatted
(numbers as numbers, not "1.234.567 ₫"); dates come as they are displayed.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from pipecrate.connectors import ConfigError, Field, TestResult
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError, google
from pipecrate.sources.google import KEY_LIMIT, TOKEN_URL  # noqa: F401 - re-exported
from pipecrate.sources.snapshot import SnapshotSource, table_names

ID_PATTERN = r"[a-zA-Z0-9_-]{20,128}"
URL_RE = re.compile(rf"https://docs\.google\.com/spreadsheets/d/({ID_PATTERN})(?:[/?#].*)?")
READ_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"
MAX_TABS = 200


def spreadsheet_id(text: str | None) -> str:
    """The ID from a Google Sheets URL, or the ID itself; '' when it is neither."""
    value = (text or "").strip()
    match = URL_RE.fullmatch(value)
    if match:
        return match[1]
    return value if re.fullmatch(ID_PATTERN, value) else ""


def _get(url: str, params: dict, key: dict, what: str) -> dict:
    return google.call("GET", url, key, READ_SCOPE, what=what, params=params, denied=(
        "Share the spreadsheet with {email} as Viewer (Share in Google Sheets), and check "
        "the link."))


def _text(cell) -> str:
    if isinstance(cell, bool):
        return "true" if cell else "false"
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    if isinstance(cell, int | float | str):
        return str(cell)
    raise SourceReadError("Google Sheets returned an invalid response.")


class SheetsSource(SnapshotSource):
    id = "google-sheets"
    title = "Google Sheets"
    description = "Read tabs of spreadsheets shared with your service account."
    name_placeholder = "Google service account"
    schema = ""
    schema_prompt = {
        "label": "Google Sheet URL", "placeholder": "https://docs.google.com/spreadsheets/d/…/edit",
        "help": "Paste the spreadsheet's link. Each tab becomes a table.", "action": "Load tabs"}
    fields = (
        Field("credentials", "Service account key (JSON)", doc="google-key",
              kind="file", required=True,
              secret=True, accept=".json,application/json", max_bytes=KEY_LIMIT, paste=True,
              help="From Google Cloud: IAM, Service accounts, Keys, Add key, JSON. Enable the "
                   "Google Sheets API in the same project."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        if not settings.google_sheets_enabled:
            raise ConfigError({"type": "Google Sheets preview is disabled on this installation."})
        credentials = google.key_from(secret, stored_secret, READ_SCOPE)
        return {"serviceAccount": credentials["client_email"]}, credentials

    def target(self, config: dict) -> str:
        return config.get("serviceAccount") or "Service account"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return google.masks(secret)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        """Sign in with the key; spreadsheets are chosen per connection."""
        return google.sign_in(secret, READ_SCOPE,
                              "Share each spreadsheet with {email} as Viewer.")

    def schema_of(self, config: dict, schema: str | None) -> str:
        return spreadsheet_id(schema)

    def tabs(self, config: dict, secret: dict | None, schema: str) -> list[tuple[str, str]]:
        if not schema:
            raise SourceReadError("Paste the spreadsheet's link.")
        data = _get(f"{SHEETS_URL}/{schema}", {"fields": "sheets.properties.title"},
                    secret or {}, "the spreadsheet")
        titles = [s.get("properties", {}).get("title", "") for s in data.get("sheets", [])]
        if not titles or any(not isinstance(t, str) for t in titles):
            raise SourceReadError("Google Sheets returned an invalid response.")
        return table_names(titles[:MAX_TABS])

    def values(self, config: dict, secret: dict | None, schema: str, title: str,
               limit: int | None) -> list[list[str]]:
        a1 = "'" + title.replace("'", "''") + "'" + (f"!1:{limit}" if limit else "")
        data = _get(f"{SHEETS_URL}/{schema}/values/{quote(a1, safe='')}",
                    {"majorDimension": "ROWS", "valueRenderOption": "UNFORMATTED_VALUE",
                     "dateTimeRenderOption": "FORMATTED_STRING"}, secret or {}, f"tab {title!r}")
        rows = data.get("values", [])
        if not isinstance(rows, list) or any(not isinstance(r, list) for r in rows):
            raise SourceReadError("Google Sheets returned an invalid response.")
        return [[_text(c) for c in row] for row in rows]

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict:
        prompt = {**self.schema_prompt,
                  "help": f"Share it with {config.get('serviceAccount', 'the service account')} "
                          "as Viewer, then paste its link. Each tab becomes a table."}
        if not self.schema_of(config, schema):
            return {"schemas": [], "schema": "", "tables": [], "schemaPrompt": prompt}
        return {**super().discover(config, secret, schema), "schemaPrompt": prompt}
