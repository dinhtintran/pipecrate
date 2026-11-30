"""Read one shared Google Sheets tab through a customer-owned service account."""

from __future__ import annotations

import json
import re
from urllib.parse import quote

from pipecrate.connectors import ConfigError, Field
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError
from pipecrate.sources.snapshot import Snapshot, SnapshotSource, read_snapshot

KEY_LIMIT = 16 * 1024
RESPONSE_LIMIT = 5 * 1024 * 1024
ID_PATTERN = r"[a-zA-Z0-9_-]{1,128}"
TOKEN_URL = "https://oauth2.googleapis.com/token"
READ_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"


def _credentials(key: dict):
    from google.oauth2.service_account import Credentials

    return Credentials.from_service_account_info(key, scopes=[READ_SCOPE])


def _key_file(raw: str) -> dict:
    try:
        if len(raw.encode("utf-8")) > KEY_LIMIT:
            raise ValueError
        key = json.loads(raw)
        if not isinstance(key, dict) or key.get("type") != "service_account":
            raise ValueError
        values = {name: key[name] for name in ("client_email", "private_key")}
        if any(not isinstance(value, str) or not value for value in values.values()):
            raise ValueError
        key_id = key.get("private_key_id")
        if key_id and isinstance(key_id, str):
            values["private_key_id"] = key_id
        # Only accept the standard Google token endpoint. The key file cannot override it.
        values["token_uri"] = TOKEN_URL
        _credentials(values)
    except (ValueError, TypeError, KeyError):
        raise ConfigError({"credentials": "Choose a valid Google service account JSON key."}) \
            from None
    return values


def _fetch_values(spreadsheet_id: str, tab: str, key: dict) -> list:
    from google.auth import exceptions
    from google.auth.transport.requests import AuthorizedSession
    from requests import RequestException

    a1_range = "'" + tab.replace("'", "''") + "'"
    url = f"{SHEETS_URL}/{spreadsheet_id}/values/{quote(a1_range, safe='')}"
    try:
        with AuthorizedSession(_credentials(key), refresh_timeout=10) as session, session.get(
            url, params={"majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE"},
            timeout=(5, 20), max_allowed_time=30, stream=True, allow_redirects=False,
        ) as response:
            if response.status_code == 400:
                raise SourceReadError("Check that the tab name matches the spreadsheet.")
            if response.status_code in (403, 404):
                raise SourceReadError("Check that the Sheets API is enabled and the spreadsheet "
                                      "is shared with the service account as Viewer.")
            if response.status_code == 429:
                raise SourceReadError("Google Sheets is rate limiting requests. Retry later.")
            if response.status_code != 200:
                raise SourceReadError("Google Sheets could not return the tab. Retry later.")
            content = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if len(content) + len(chunk) > RESPONSE_LIMIT:
                    raise SourceReadError("The Sheets response exceeds 5 MiB. Use a smaller tab.")
                content.extend(chunk)
        data = json.loads(content)
        if not isinstance(data, dict) or not isinstance(data.get("values", []), list):
            raise SourceReadError("Google Sheets returned an invalid response.")
        return data.get("values", [])
    except exceptions.RefreshError:
        raise SourceReadError("Google could not authenticate the service account. "
                              "Check that the JSON key is still active.") from None
    except (exceptions.TransportError, RequestException):
        raise SourceReadError("Could not reach Google Sheets. Check the network and retry.") \
            from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise SourceReadError("Google Sheets returned an invalid response.") from None


class SheetsSource(SnapshotSource):
    id = "google-sheets"
    title = "Google Sheets"
    description = "Read a shared spreadsheet tab using your service account."
    name_placeholder = "Sales sheet"
    schema = "sheet"
    fields = (
        Field("spreadsheet", "Spreadsheet URL or ID", required=True,
              placeholder="https://docs.google.com/spreadsheets/d/…/edit"),
        Field("tab", "Tab name", required=True, placeholder="Sheet1",
              help="The first row contains the column names."),
        Field("credentials", "Service account key", kind="file", required=True, secret=True,
              accept=".json,application/json", max_bytes=KEY_LIMIT,
              help="Enable the Google Sheets API and share the spreadsheet with this account "
                   "as Viewer."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        if not settings.google_sheets_enabled:
            raise ConfigError({"type": "Google Sheets preview is disabled on this installation."})
        spreadsheet = config.get("spreadsheet")
        if isinstance(spreadsheet, str):
            spreadsheet = spreadsheet.strip()
            match = re.fullmatch(
                rf"https://docs\.google\.com/spreadsheets/d/({ID_PATTERN})(?:[/?#].*)?",
                spreadsheet,
            )
            if match:
                spreadsheet = match[1]
        if not isinstance(spreadsheet, str) or not re.fullmatch(ID_PATTERN, spreadsheet):
            raise ConfigError({"spreadsheet": "Enter a Google Sheets URL or spreadsheet ID."})
        tab = config.get("tab")
        if not isinstance(tab, str) or not tab.strip() or len(tab) > 100:
            raise ConfigError({"tab": "Enter the tab name (up to 100 characters)."})
        raw = (secret or {}).get("credentials")
        if raw is None and stored_secret:
            credentials = stored_secret
        elif isinstance(raw, str) and 0 < len(raw) <= KEY_LIMIT:
            credentials = _key_file(raw)
        else:
            raise ConfigError({"credentials": "Choose a service account JSON key up to 16 KiB."})
        return {"spreadsheet": spreadsheet, "tab": tab}, credentials

    def target(self, config: dict) -> str:
        return config["tab"]

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return list((secret or {}).get("private_key", "").splitlines())

    def read(self, config: dict, secret: dict | None) -> Snapshot:
        if not secret:
            raise SourceReadError("Save a Google service account JSON key first.")
        values = _fetch_values(config["spreadsheet"], config["tab"], secret)
        if any(not isinstance(row, list) or any(not isinstance(cell, str) for cell in row)
               for row in values):
            raise SourceReadError("Google Sheets returned an invalid response.")
        return read_snapshot(values, allow_short_rows=True)
