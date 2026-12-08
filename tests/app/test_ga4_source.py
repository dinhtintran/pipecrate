"""Google Analytics 4: settings, discovery, paging and daily incremental reads (D-030)."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.sources import SourceReadError, catalog, ga4, google
from pipecrate.sources.ga4 import Ga4Source, property_id, snake
from pipecrate.worker import _hints

from app_helpers import app_parts, setup  # noqa: F401 - fixtures

KEY = {"client_email": "reports@example.invalid", "private_key": "x", "token_uri": "t"}
TODAY = dt.date.today()


def day(offset: int) -> str:
    return (TODAY - dt.timedelta(days=offset)).strftime("%Y%m%d")


class FakeGa4:
    """runReport answers: daily_overview rows for the last five days, two per page."""

    def __init__(self, status=200, admin=True):
        self.bodies, self.status, self.admin, self.checked = [], status, admin, []

    def __call__(self, method, url, key, scope, *, what, denied, params=None, body=None):
        assert scope == ga4.SCOPE
        if url == ga4.ADMIN:
            if not self.admin:  # the Admin API is off
                raise SourceReadError(denied)
            return {"accountSummaries": [{"displayName": "Shop", "propertySummaries": [
                {"property": "properties/123456789", "displayName": "Web"},
                {"property": "properties/987", "displayName": "App"}]}]}
        if self.status == 403:
            raise SourceReadError(denied.format(email=key["client_email"]))
        if url.endswith("/metadata"):
            return {"dimensions": [{"apiName": "date", "uiName": "Date", "category": "Time"},
                                   {"apiName": "itemName", "uiName": "Item name",
                                    "category": "Ecommerce"}],
                    "metrics": [{"apiName": "itemRevenue", "uiName": "Item revenue"}]}
        if url.endswith(":checkCompatibility"):
            self.checked.append(body)
            names = [m["name"] for m in body["metrics"]]
            return {"metricCompatibilities": [
                {"metricMetadata": {"apiName": n},
                 "compatibility": "INCOMPATIBLE" if n == "cohortActiveUsers" else "COMPATIBLE"}
                for n in names]}
        assert url.endswith(":runReport") and method == "POST"
        self.bodies.append(body)
        if body["metrics"][0]["name"] == "itemRevenue":  # a custom report
            return {"metricHeaders": [{"name": "itemRevenue", "type": "TYPE_CURRENCY"},
                                      {"name": "itemsPurchased", "type": "TYPE_INTEGER"}],
                    "rows": [{"dimensionValues": [{"value": day(1)}, {"value": "Tea"}],
                              "metricValues": [{"value": "12.5"}, {"value": "3"}]}],
                    "rowCount": 1}
        start = dt.date.fromisoformat(body["dateRanges"][0]["startDate"])
        rows = [{"dimensionValues": [{"value": day(i)}],
                 "metricValues": [{"value": str(10 + i)}] + [{"value": "0.5"}] * 9}
                for i in range(4, -1, -1)
                if dt.datetime.strptime(day(i), "%Y%m%d").date() >= start]
        page = rows[body["offset"]:body["offset"] + body["limit"]]
        return {"rows": page, "rowCount": len(rows)}


def test_settings_property_ids_and_names(app_parts):
    _, _, settings = app_parts
    source = Ga4Source()
    raw = __import__("json").dumps({"type": "service_account", **KEY})
    try:
        config, secret = source.parse({"startDate": "2025-01-01"}, {"credentials": raw}, None,
                                      settings)
    except ConfigError as exc:  # the fake key cannot build credentials; check the shape only
        assert "credentials" in exc.fields
    with pytest.raises(ConfigError) as caught:
        source.parse({"startDate": "01/02/2025"}, None, KEY, settings)
    assert "startDate" in caught.value.fields
    config, secret = source.parse({"startDate": ""}, None, KEY, settings)
    assert config == {"serviceAccount": "reports@example.invalid", "startDate": ""}
    assert secret == KEY
    assert property_id("properties/123456789") == "123456789" and property_id("12a") == ""
    assert snake("sessionCampaignName") == "session_campaign_name"
    types = {t["id"]: t["available"] for t in catalog(settings)["types"]}
    assert types["ga4"] is False  # a preview, like Google Sheets
    enabled = replace(settings, google_sheets_enabled=True)
    assert {t["id"]: t["available"] for t in catalog(enabled)["types"]}["ga4"] is True


def test_discovery_checks_access_and_offers_reports(monkeypatch):
    fake = FakeGa4()
    monkeypatch.setattr(google, "call", fake)
    source = Ga4Source()
    listed = source.discover({}, KEY, None)  # the first property is chosen
    assert listed["schemas"] == ["123456789", "987"] and listed["schema"] == "123456789"
    assert listed["schemaLabels"]["987"] == "App (Shop)" and "schemaPrompt" not in listed
    assert listed["reportFields"]["dimensions"][1] == {
        "name": "itemName", "label": "Item name", "category": "Ecommerce"}
    monkeypatch.setattr(google, "call", fake := FakeGa4(admin=False))
    empty = source.discover({"serviceAccount": "reports@example.invalid"}, KEY, None)
    assert empty["tables"] == [] and "reports@example.invalid" in empty["schemaPrompt"]["help"]
    found = source.discover({}, KEY, "properties/123456789")  # typed when there is no list
    assert found["schemas"] == ["123456789"] and fake.bodies[0]["limit"] == 1
    tables = {t["name"]: t for t in found["tables"]}
    assert set(tables) == set(ga4.REPORTS)
    traffic = tables["traffic_sources"]
    assert traffic["primaryKey"] == ["date", "session_source", "session_medium",
                                     "session_campaign_name"]
    assert (traffic["suggestedCursor"], traffic["suggestedMode"]) == ("date", "merge")
    types = {c["name"]: c["type"] for c in tables["daily_overview"]["columns"]}
    assert (types["date"], types["sessions"], types["engagement_rate"]) == (
        "DATE", "BIGINT", "DOUBLE")
    monkeypatch.setattr(google, "call", FakeGa4(status=403))
    with pytest.raises(SourceReadError, match="not shared with reports@example.invalid"):
        source.discover({}, KEY, "123456789")


def test_connection_test_names_the_missing_step(monkeypatch):
    from pipecrate.connectors import TestResult

    source = Ga4Source()
    monkeypatch.setattr(google, "sign_in", lambda *a: TestResult(True, []))
    monkeypatch.setattr(google, "call", FakeGa4())
    result = source.test({}, KEY, None)
    assert result.ok and [c.id for c in result.checks] == ["signin", "properties", "reports"]
    assert "2 shared: Web (Shop), App (Shop)" in result.checks[1].detail

    class NoProperties(FakeGa4):
        def __call__(self, method, url, *args, **kwargs):
            if url == ga4.ADMIN:
                return {}
            return super().__call__(method, url, *args, **kwargs)

    monkeypatch.setattr(google, "call", NoProperties())
    result = source.test({}, KEY, None)
    assert not result.ok and "No GA4 property is shared with reports@example.invalid" in (
        result.checks[-1].detail)
    monkeypatch.setattr(google, "call", FakeGa4(status=403))
    result = source.test({}, KEY, None)
    assert not result.ok and result.checks[-1].id == "reports"


def test_a_turned_off_api_is_named_with_its_project():
    import io
    import json

    class Response:
        def __init__(self, body):
            self.raw = io.BytesIO(json.dumps(body).encode())
            self.raw.read = lambda n, decode_content=False, _r=self.raw: io.BytesIO.read(_r, n)

    off = Response({"error": {"code": 403, "status": "PERMISSION_DENIED", "details": [
        {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "SERVICE_DISABLED",
         "metadata": {"service": "analyticsdata.googleapis.com"}}]}})
    service = google.disabled_api(off)
    assert service == "analyticsdata.googleapis.com"
    text = google.enable_message(service, "pc@shop-data.iam.gserviceaccount.com")
    assert "Google Analytics Data API is turned off in Google Cloud project shop-data" in text
    assert "apis/library/analyticsdata.googleapis.com?project=shop-data" in text
    denied = Response({"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "x"}})
    assert google.disabled_api(denied) is None
    sneaky = Response({"error": {"details": [{"reason": "SERVICE_DISABLED",
                                              "metadata": {"service": "evil.example.com/x"}}]}})
    assert google.disabled_api(sneaky) is None


def test_runs_page_through_reports_and_read_the_last_days_again(monkeypatch):
    import dlt

    os.environ["RUNTIME__DLTHUB_TELEMETRY"] = "false"
    fake = FakeGa4()
    monkeypatch.setattr(google, "call", fake)
    monkeypatch.setattr(ga4, "PAGE", 2)
    table = {"name": "daily_overview", "mode": "merge", "cursor": "date"}
    config = {"startDate": (TODAY - dt.timedelta(days=30)).isoformat()}
    counts = []
    with tempfile.TemporaryDirectory() as tmp:
        for _ in range(2):
            with Ga4Source().extract(config, KEY, "123456789", [table]) as source:
                hints = _hints(table, "", lakehouse=False, lag=Ga4Source.cursor_lag)
                source.resources["daily_overview"].apply_hints(
                    **{**hints, "write_disposition": "append"})
                pipeline = dlt.pipeline(pipeline_name="ga4_test", pipelines_dir=f"{tmp}/p",
                                        dataset_name="d", destination=dlt.destinations.filesystem(
                                            bucket_url=Path(tmp, "out").as_uri()))
                pipeline.run(source, loader_file_format="jsonl", schema=dlt.Schema("ga4_test"))
                counts.append(pipeline.last_trace.last_normalize_info.row_counts.get(
                    "daily_overview", 0))
    first_run = [b for b in fake.bodies if b["dateRanges"][0]["startDate"] == config["startDate"]]
    assert [b["offset"] for b in first_run] == [0, 2, 4]  # three pages of two rows
    second = fake.bodies[-1]["dateRanges"][0]["startDate"]
    assert second == (TODAY - dt.timedelta(days=2)).isoformat()  # the last two days again
    assert counts[0] == 5 and counts[1] == 3  # re-read days come back for Upsert


def test_unknown_reports_are_refused():
    with pytest.raises(SourceReadError), Ga4Source().extract({}, KEY, "123", [
            {"name": "nope", "mode": "full"}]):
        pass


def test_custom_reports_are_checked_and_typed_from_ga4(monkeypatch):
    fake = FakeGa4()
    monkeypatch.setattr(google, "call", fake)
    source = Ga4Source()
    custom = {"name": "items", "mode": "merge", "cursor": "date", "options": {
        "dimensions": ["itemName"], "metrics": ["itemRevenue", "itemsPurchased"],
        "startDate": (TODAY - dt.timedelta(days=10)).isoformat()}}
    ready = {"name": "pages", "mode": "merge", "cursor": "date"}
    source.check_tables({}, KEY, "123456789", [ready, custom])
    assert fake.checked == [{"dimensions": [{"name": "date"}, {"name": "itemName"}],
                             "metrics": [{"name": "itemRevenue"}, {"name": "itemsPurchased"}]}]
    clash = {**custom, "options": {**custom["options"], "metrics": ["cohortActiveUsers"]}}
    with pytest.raises(ConfigError, match="cohortActiveUsers"):
        source.check_tables({}, KEY, "123456789", [clash])
    for bad in ({**custom, "name": "Items!"},
                {**custom, "options": {**custom["options"], "metrics": []}},
                {**ready, "options": {"startDate": (TODAY + dt.timedelta(1)).isoformat()}}):
        with pytest.raises(ConfigError):
            source.check_tables({}, KEY, "123456789", [bad])

    with source.extract({}, KEY, "123456789", [custom]) as dlt_source:
        rows = list(dlt_source.resources["items"])
    assert rows == [{"date": TODAY - dt.timedelta(days=1), "item_name": "Tea",
                     "item_revenue": 12.5, "items_purchased": 3}]  # integer from the header
    assert fake.bodies[-1]["dateRanges"][0]["startDate"] == custom["options"]["startDate"]


def test_connections_check_custom_reports_and_table_options(setup, monkeypatch):
    from pipecrate.db import Source

    client, db, _, postgres, dest = setup
    fake = FakeGa4()
    monkeypatch.setattr(google, "call", fake)
    with db.session() as session:  # a saved GA4 source (the key was checked when saved)
        row = Source(name="GA4", type="ga4", config={"serviceAccount": KEY["client_email"]},
                     secret=client.app.state.vault.encrypt(KEY))
        session.add(row)
        session.flush()
        ga4_id = row.id

    def create(source_id, tables, name="Web"):
        return client.post("/api/connections", json={
            "name": name, "sourceId": source_id, "destinationId": dest["id"],
            "config": {"schema": "123456789", "tablePrefix": "ga_", "tables": tables}})

    items = {"name": "items", "mode": "merge", "cursor": "date", "options": {
        "dimensions": ["itemName"], "metrics": ["itemRevenue"], "startDate": "2026-01-01"}}
    clash = {**items, "options": {**items["options"], "metrics": ["cohortActiveUsers"]}}
    refused = create(ga4_id, [clash])
    assert refused.status_code == 422 and "cohortActiveUsers" in refused.json()[
        "detail"]["fields"]["tables"]
    created = create(ga4_id, [{"name": "pages", "mode": "merge", "cursor": "date"}, items])
    assert created.status_code == 201, created.text
    assert created.json()["config"]["tables"][1]["options"] == items["options"]
    assert created.json()["config"]["tables"][0] == {"name": "pages", "mode": "merge",
                                                     "cursor": "date"}
    spreadsheet = create(ga4_id, [{"name": "pages", "mode": "full",
                                   "options": {"startCell": "A3"}}], name="Web 2")
    assert spreadsheet.status_code == 422
    assert "startCell" in spreadsheet.json()["detail"]["fields"]["tables"]
    database = create(postgres["id"], [{"name": "orders", "mode": "full",
                                        "options": {"startDate": "2026-01-01"}}], name="DB")
    assert database.status_code == 422
