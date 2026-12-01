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

from pipecrate.connectors import Check, ConfigError, Field, TestResult
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError, google

SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
API = "https://analyticsdata.googleapis.com/v1beta/properties"
ADMIN = "https://analyticsadmin.googleapis.com/v1beta/accountSummaries"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
MAX_PROPERTIES = 500
CURSOR_LAG = 2  # days read again on each run, as GA4 finishes processing them
PAGE = 50_000
MAX_ROWS = 2_000_000
DEFAULT_DAYS = 365
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DENIED = ("This GA4 property is not shared with {email}. In GA4, open Admin, Property access "
          "management, and add it as a Viewer. Check the property ID too: a number such as "
          "123456789 from Admin, Property details, not a G- measurement ID.")
SHARE = ("No GA4 property is shared with {email} yet. In GA4, open Admin, Property access "
         "management, and add it as a Viewer of each property to load.")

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
    table_options = ("startDate", "dimensions", "metrics")
    schema_prompt = {"label": "GA4 property ID", "placeholder": "123456789",
                     "help": "In GA4: Admin, Property details.", "action": "Load reports"}
    fields = (
        Field("credentials", "Service account key (JSON)", doc="google-key",
              kind="file", required=True,
              secret=True, accept=".json,application/json", max_bytes=google.KEY_LIMIT,
              paste=True,
              help="From Google Cloud: IAM, Service accounts, Keys, Add key, JSON. Enable the "
                   "Google Analytics Data API and Admin API in the same project."),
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
        """Sign in, list the properties shared with the key, and read one row of the first."""
        signed = google.sign_in(secret, SCOPE, "")
        if not signed.ok:
            return signed
        email = (secret or {}).get("client_email", "")
        checks = [Check("signin", "Sign in to Google", True, f"Signed in as {email}.")]
        try:
            props = self._list_properties(secret or {})
        except SourceReadError as exc:
            checks.append(Check("properties", "GA4 properties shared with the key", False,
                                str(exc)))
            return TestResult(False, checks)
        if not props:
            checks.append(Check("properties", "GA4 properties shared with the key", False,
                                SHARE.format(email=email)))
            return TestResult(False, checks)
        names = ", ".join(label for _, label in props[:3]) + (" …" if len(props) > 3 else "")
        checks.append(Check("properties", "GA4 properties shared with the key", True,
                            f"{len(props)} shared: {names}."))
        try:
            self._report(secret or {}, props[0][0], REPORTS["daily_overview"], "daily_overview",
                         dt.date.today() - dt.timedelta(7), "today", 0, 1)
        except SourceReadError as exc:
            checks.append(Check("reports", "Read reports", False, str(exc)))
            return TestResult(False, checks)
        checks.append(Check("reports", "Read reports", True,
                            f"Read a report of {props[0][1]}."))
        return TestResult(True, checks)

    # -- reports ------------------------------------------------------------------------

    def _start(self, config: dict, table: dict | None = None) -> dt.date:
        chosen = ((table or {}).get("options") or {}).get("startDate") or config.get("startDate")
        if chosen:
            return dt.date.fromisoformat(chosen)
        return dt.date.today() - dt.timedelta(days=DEFAULT_DAYS)

    @staticmethod
    def spec(table: dict) -> tuple[list[str], list[str]]:
        """(dimensions, metrics): a ready-made report, or a custom one from the options.
        Custom reports always start with `date`, the cursor."""
        options = table.get("options") or {}
        if table["name"] in REPORTS and not options.get("metrics"):
            return REPORTS[table["name"]]
        dimensions = list(dict.fromkeys(["date", *(options.get("dimensions") or [])]))
        return dimensions, list(dict.fromkeys(options.get("metrics") or []))

    def _report(self, secret: dict, prop: str, spec: tuple[list[str], list[str]], what: str,
                start: dt.date, end: str, offset: int, limit: int) -> dict:
        dimensions, metrics = spec
        return google.call("POST", f"{API}/{prop}:runReport", secret, SCOPE,
                           what=f"the {what} report", denied=DENIED, body={
                               "dateRanges": [{"startDate": start.isoformat(), "endDate": end}],
                               "dimensions": [{"name": d} for d in dimensions],
                               "metrics": [{"name": m} for m in metrics],
                               "limit": limit, "offset": offset, "keepEmptyRows": False})

    def rows(self, secret: dict, prop: str, table: dict, start: dt.date):
        """All rows of a report from `start` to today, a page at a time."""
        dimensions, metrics = spec = self.spec(table)
        offset, integers = 0, {m for m in metrics if m in INTEGER}
        while True:
            data = self._report(secret, prop, spec, table["name"], start, "today", offset, PAGE)
            # Types as GA4 reports them (custom reports have no fixed list).
            integers |= {h.get("name") for h in data.get("metricHeaders") or []
                         if h.get("type") == "TYPE_INTEGER"}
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
                        int(float(value)) if name in integers else float(value))
                yield record
            offset += len(page)
            total = int(data.get("rowCount") or 0)
            if not page or offset >= total:
                return
            if offset >= MAX_ROWS:
                raise SourceReadError(f"The {table['name']} report has more than {MAX_ROWS:,} "
                                      "rows. Choose a later start date.")

    def properties(self, secret: dict) -> list[tuple[str, str]]:
        """(property ID, "Property (Account)") the service account can read. Empty when the
        Admin API is off: the ID is then typed in."""
        try:
            return self._list_properties(secret)
        except SourceReadError:
            return []

    def _list_properties(self, secret: dict) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        token = ""
        while len(found) < MAX_PROPERTIES:
            data = google.call("GET", ADMIN, secret, SCOPE, what="the GA4 properties",
                               denied="Google refused to list the GA4 properties of {email}.",
                               params={"pageSize": 200, "pageToken": token})
            for account in data.get("accountSummaries") or []:
                for prop in account.get("propertySummaries") or []:
                    pid = property_id(prop.get("property"))
                    if pid:
                        found.append((pid, f"{prop.get('displayName') or pid} "
                                           f"({account.get('displayName') or 'account'})"))
            token = data.get("nextPageToken") or ""
            if not token:
                break
        return found

    def report_fields(self, secret: dict, prop: str) -> dict:
        """The dimensions and metrics of a property, for custom reports."""
        data = google.call("GET", f"{API}/{prop}/metadata", secret, SCOPE,
                           what="the property's fields", denied=DENIED)

        def listed(items):
            return [{"name": i.get("apiName"), "label": i.get("uiName") or i.get("apiName"),
                     "category": i.get("category") or "Other"}
                    for i in items or [] if isinstance(i.get("apiName"), str)]

        return {"dimensions": listed(data.get("dimensions")),
                "metrics": listed(data.get("metrics"))}

    def check_tables(self, config: dict, secret: dict | None, schema: str,
                     tables: list[dict]) -> None:
        """Custom reports: a valid name, at most 9 dimensions and 10 metrics, and a
        combination GA4 accepts (its checkCompatibility API)."""
        prop = property_id(schema)
        for table in tables:
            start = (table.get("options") or {}).get("startDate")
            try:
                if start and dt.date.fromisoformat(start) > dt.date.today():
                    raise ValueError
            except ValueError:
                raise ConfigError({"tables": f"{table['name']}: the start date must be a past "
                                             "date."}) from None
            if table["name"] in REPORTS and not (table.get("options") or {}).get("metrics"):
                continue
            if not NAME_RE.match(table["name"]):
                raise ConfigError({"tables": f"{table['name']}: use lowercase letters, digits "
                                             "and _, starting with a letter."})
            dimensions, metrics = self.spec(table)
            if not metrics or len(metrics) > 10 or len(dimensions) > 9:
                raise ConfigError({"tables": f"{table['name']}: choose 1 to 10 metrics and at "
                                             "most 8 dimensions besides date."})
            data = google.call("POST", f"{API}/{prop}:checkCompatibility", secret or {}, SCOPE,
                               what=f"the {table['name']} report", denied=DENIED, body={
                                   "dimensions": [{"name": d} for d in dimensions],
                                   "metrics": [{"name": m} for m in metrics]})
            clash = [c.get(kind, {}).get("apiName")
                     for key, kind in (("dimensionCompatibilities", "dimensionMetadata"),
                                       ("metricCompatibilities", "metricMetadata"))
                     for c in data.get(key) or [] if c.get("compatibility") == "INCOMPATIBLE"]
            if clash:
                raise ConfigError({"tables": f"{table['name']}: GA4 cannot report "
                                             f"{', '.join(n for n in clash if n)} together "
                                             "with the other fields. Remove them."})

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict:
        email = config.get("serviceAccount", "the service account")
        props = self.properties(secret or {})
        prompt = {**self.schema_prompt,
                  "help": f"No property is listed for {email}. Add it as a Viewer in GA4 "
                          "(Admin, Property access management), then choose the source again. "
                          "Or type the property ID from Admin, Property details: a number, "
                          "not a G- measurement ID."}
        prop = property_id(schema) or (props[0][0] if props else "")
        found: dict[str, Any] = {"schemas": [p for p, _ in props], "schema": prop,
                                 "schemaLabels": dict(props), "tables": []}
        if not props:
            found["schemaPrompt"] = prompt
        if not prop:
            return found
        # A one-row request proves access before tables are offered.
        self._report(secret or {}, prop, REPORTS["daily_overview"], "daily_overview",
                     dt.date.today() - dt.timedelta(7), "today", 0, 1)
        if prop not in found["schemas"]:
            found["schemas"] = [prop, *found["schemas"]]
        for name, (dimensions, metrics) in REPORTS.items():
            columns = [{"name": snake(d), "type": "DATE" if d == "date" else "VARCHAR",
                        "nullable": d != "date"} for d in dimensions]
            columns += [{"name": snake(m), "type": _type(m).upper(), "nullable": True}
                        for m in metrics]
            found["tables"].append({
                "name": name, "columns": columns, "primaryKey": [snake(d) for d in dimensions],
                "suggestedCursor": "date", "suggestedMode": "merge",
                "supportedModes": list(self.sync_modes)})
        found["reportFields"] = self.report_fields(secret or {}, prop)
        found["defaultStart"] = self._start(config).isoformat()
        return found

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        import dlt

        prop = property_id(schema)
        if not prop or any(t["name"] not in REPORTS and not (t.get("options") or {}).get(
                "metrics") for t in tables):
            raise SourceReadError("Choose reports of a GA4 property.")

        def resource(table: dict):
            name = table["name"]
            first = self._start(config, table)
            dimensions, metrics = self.spec(table)
            columns = {snake(d): {"data_type": "date" if d == "date" else "text"}
                       for d in dimensions}
            # Custom metrics are typed from GA4's answer (whole numbers stay bigint).
            columns.update({snake(m): {"data_type": _type(m)} for m in metrics
                            if m in INTEGER or not (table.get("options") or {}).get("metrics")})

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
                for record in self.rows(secret or {}, prop, table, start):
                    batch.append(record)
                    if len(batch) == 5000:
                        yield batch
                        batch = []
                if batch:
                    yield batch

            return report()

        @dlt.source(name="ga4")
        def source():
            return [resource(t) for t in tables]

        yield source()
