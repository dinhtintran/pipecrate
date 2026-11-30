"""Google Analytics 4: settings, discovery, paging and daily incremental reads (D-030)."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from dataclasses import replace

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.sources import SourceReadError, catalog, ga4, google
from pipecrate.sources.ga4 import Ga4Source, property_id, snake
from pipecrate.worker import _hints

from app_helpers import app_parts  # noqa: F401 - fixture

KEY = {"client_email": "reports@example.invalid", "private_key": "x", "token_uri": "t"}
TODAY = dt.date.today()


def day(offset: int) -> str:
    return (TODAY - dt.timedelta(days=offset)).strftime("%Y%m%d")


class FakeGa4:
    """runReport answers: daily_overview rows for the last five days, two per page."""

    def __init__(self, status=200):
        self.bodies, self.status = [], status

    def __call__(self, method, url, key, scope, *, what, denied, params=None, body=None):
        assert scope == ga4.SCOPE and url.endswith(":runReport") and method == "POST"
        if self.status == 403:
            raise SourceReadError(denied.format(email=key["client_email"]))
        self.bodies.append(body)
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
    empty = source.discover({"serviceAccount": "reports@example.invalid"}, KEY, None)
    assert empty["tables"] == [] and "reports@example.invalid" in empty["schemaPrompt"]["help"]
    found = source.discover({}, KEY, "123456789")
    assert found["schema"] == "123456789" and fake.bodies[0]["limit"] == 1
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
    with pytest.raises(SourceReadError, match="reports@example.invalid as a Viewer"):
        source.discover({}, KEY, "123456789")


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
                                            bucket_url=f"file://{tmp}/out"))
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
