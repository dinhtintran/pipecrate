"""Google Analytics 4 reports through a customer-owned service account (D-030).

The source holds the service account key and the first day to load. A connection names
the GA4 property (its numeric ID, stored as the connection's schema); each table is a
ready-made report (overview, traffic sources, pages, events, devices, locations) of the
Analytics Data API.

Reports are daily: the `date` column is the cursor and the dimensions are the key. GA4 keeps
processing the last day or two, so each run reads again from CURSOR_LAG days before the
last loaded date and Upsert replaces those rows (dlt's incremental `lag`).
"""

# No `from __future__ import annotations`: dlt reads the resource's `cursor` annotation at
# runtime to pass the incremental state in.
import datetime as dt
import re
from contextlib import contextmanager
from typing import Any

from pipecrate.connectors import ConfigError, Field, TestResult
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError, google

SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
API = "https://analyticsdata.googleapis.com/v1beta/properties"
CURSOR_LAG = 2  # days read again on each run, as GA4 finishes processing them
PAGE = 50_000
MAX_ROWS = 2_000_000
DEFAULT_DAYS = 365
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DENIED = ("Add {email} as a Viewer of this GA4 property (Admin, Property access management), "
          "and enable the Google Analytics Data API in the key's Google Cloud project.")

# report -> (dimensions, metrics). At most 9 dimensions and 10 metrics per request.
REPORTS: dict[str, tuple[list[str], list[str]]] = {
    "daily_overview": (["date"], [
        "sessions", "totalUsers", "newUsers", "activeUsers", "screenPageViews",
        "engagedSessions", "engagementRate", "averageSessionDuration", "keyEvents",
        "totalRevenue"]),
    "traffic_sources": (["date", "sessionSource", "sessionMedium", "sessionCampaignName"], [
        "sessions", "totalUsers", "newUsers", "engagedSessions", "keyEvents", "totalRevenue"]),
    "pages": (["date", "pagePath", "pageTitle"], [
        "screenPageViews", "totalUsers", "userEngagementDuration"]),
    "events": (["date", "eventName"], ["eventCount", "totalUsers"]),
    "devices": (["date", "deviceCategory", "operatingSystem", "browser"], [
        "sessions", "totalUsers"]),
    "locations": (["date", "country", "region", "city"], ["sessions", "totalUsers"]),
}
INTEGER = {"sessions", "totalUsers", "newUsers", "activeUsers", "screenPageViews",
           "engagedSessions", "eventCount", "userEngagementDuration"}


def snake(name: str) -> str:
    """sessionSource -> session_source."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def property_id(text: str | None) -> str:
    """'123456789' or 'properties/123456789' -> '123456789'; '' when it is neither."""
    value = (text or "").strip().removeprefix("properties/")
    return value if re.fullmatch(r"\d{1,20}", value) else ""


def _type(metric: str) -> str:
    return "bigint" if metric in INTEGER else "double"


class Ga4Source:
    id = "ga4"
    title = "Google Analytics 4"
    description = "Daily reports of a GA4 property, through your service account."
    name_placeholder = "Google Analytics"
    sync_modes = ("full", "merge")
    cursor_lag = CURSOR_LAG
    schema_prompt = {"label": "GA4 property ID", "placeholder": "123456789",
                     "help": "In GA4: Admin, Property details.", "action": "Load reports"}
    fields = (
        Field("credentials", "Service account key (JSON)", kind="file", required=True,
              secret=True, accept=".json,application/json", max_bytes=google.KEY_LIMIT,
              paste=True,
              help="From Google Cloud: IAM, Service accounts, Keys, Add key, JSON. Enable the "
                   "Google Analytics Data API in the same project."),
        Field("startDate", "Load history from", placeholder="2025-01-01",
              help=f"The first day to load (YYYY-MM-DD). Empty: the last {DEFAULT_DAYS} days."),
    )

    # -- settings ---------------------------------------------------------------------

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        start = str(config.get("startDate") or "").strip()
        if start:
            try:
                if not DATE_RE.match(start) or dt.date.fromisoformat(start) > dt.date.today():
                    raise ValueError
            except ValueError:
                raise ConfigError({"startDate": "Enter a past date as YYYY-MM-DD."}) from None
        key = google.key_from(secret, stored_secret, SCOPE)
        return {"serviceAccount": key["client_email"], "startDate": start}, key

    def target(self, config: dict) -> str:
        return config.get("serviceAccount") or "Service account"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return google.masks(secret)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        return google.sign_in(secret, SCOPE, "Add {email} as a Viewer in each GA4 property "
                                             "(Admin, Property access management).")

    # -- reports ------------------------------------------------------------------------

    def _start(self, config: dict) -> dt.date:
        if config.get("startDate"):
            return dt.date.fromisoformat(config["startDate"])
        return dt.date.today() - dt.timedelta(days=DEFAULT_DAYS)

    def _report(self, secret: dict, prop: str, report: str, start: dt.date, end: str,
                offset: int, limit: int) -> dict:
        dimensions, metrics = REPORTS[report]
        return google.call("POST", f"{API}/{prop}:runReport", secret, SCOPE,
                           what=f"the {report} report", denied=DENIED, body={
                               "dateRanges": [{"startDate": start.isoformat(), "endDate": end}],
                               "dimensions": [{"name": d} for d in dimensions],
                               "metrics": [{"name": m} for m in metrics],
                               "limit": limit, "offset": offset, "keepEmptyRows": False})

    def rows(self, secret: dict, prop: str, report: str, start: dt.date):
        """All rows of a report from `start` to today, a page at a time."""
        dimensions, metrics = REPORTS[report]
        offset = 0
        while True:
            data = self._report(secret, prop, report, start, "today", offset, PAGE)
            page = data.get("rows") or []
            for row in page:
                dims = [v.get("value", "") for v in row.get("dimensionValues", [])]
                vals = [v.get("value") for v in row.get("metricValues", [])]
                record: dict[str, Any] = {}
                for name, value in zip(dimensions, dims, strict=False):
                    record[snake(name)] = dt.datetime.strptime(value, "%Y%m%d").date() \
                        if name == "date" else value
                for name, value in zip(metrics, vals, strict=False):
                    record[snake(name)] = None if value in (None, "") else (
                        int(float(value)) if name in INTEGER else float(value))
                yield record
            offset += len(page)
            total = int(data.get("rowCount") or 0)
            if not page or offset >= total:
                return
            if offset >= MAX_ROWS:
                raise SourceReadError(f"The {report} report has more than {MAX_ROWS:,} rows. "
                                      "Choose a later history start date.")

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict:
        prompt = {**self.schema_prompt,
                  "help": f"In GA4: Admin, Property details. Add "
                          f"{config.get('serviceAccount', 'the service account')} as a Viewer "
                          "in Property access management first."}
        prop = property_id(schema)
        if not prop:
            return {"schemas": [], "schema": "", "tables": [], "schemaPrompt": prompt}
        # A one-row request proves access before tables are offered.
        self._report(secret or {}, prop, "daily_overview", dt.date.today() - dt.timedelta(7),
                     "today", 0, 1)
        tables = []
        for name, (dimensions, metrics) in REPORTS.items():
            columns = [{"name": snake(d), "type": "DATE" if d == "date" else "VARCHAR",
                        "nullable": d != "date"} for d in dimensions]
            columns += [{"name": snake(m), "type": _type(m).upper(), "nullable": True}
                        for m in metrics]
            tables.append({"name": name, "columns": columns,
                           "primaryKey": [snake(d) for d in dimensions],
                           "suggestedCursor": "date", "suggestedMode": "merge",
                           "supportedModes": list(self.sync_modes)})
        return {"schemas": [prop], "schema": prop, "tables": tables, "schemaPrompt": prompt}

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        import dlt

        prop = property_id(schema)
        if not prop or any(t["name"] not in REPORTS for t in tables):
            raise SourceReadError("Choose reports of a GA4 property.")
        first = self._start(config)

        def resource(name: str):
            dimensions, metrics = REPORTS[name]
            columns = {snake(d): {"data_type": "date" if d == "date" else "text"}
                       for d in dimensions}
            columns.update({snake(m): {"data_type": _type(m)} for m in metrics})

            @dlt.resource(name=name, primary_key=[snake(d) for d in dimensions],
                          columns=columns, max_table_nesting=0)
            def report(cursor: dlt.sources.incremental[Any] | None = None):
                start = first
                last = getattr(cursor, "last_value", None)
                if isinstance(last, str):
                    last = dt.date.fromisoformat(last[:10])
                if isinstance(last, dt.date):
                    # Read the last days again: GA4 is still processing them. With the
                    # worker's `lag`, dlt's last_value already steps back; otherwise do it here.
                    lagged = getattr(cursor, "lag", None)
                    start = max(first, last if lagged else last - dt.timedelta(days=CURSOR_LAG))
                batch: list[dict] = []
                for record in self.rows(secret or {}, prop, name, start):
                    batch.append(record)
                    if len(batch) == 5000:
                        yield batch
                        batch = []
                if batch:
                    yield batch

            return report()

        @dlt.source(name="ga4")
        def source():
            return [resource(t["name"]) for t in tables]

        yield source()
