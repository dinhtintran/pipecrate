"""Transformations API: saving, validation, schedules, pausing and starting runs."""

from __future__ import annotations

import pytest

from pipecrate.db import Run
from pipecrate.destinations.lakehouse import ensure_default
from pipecrate.settings import Settings

from app_helpers import app_parts, new_connection, setup  # noqa: F401 - fixtures

LAKE = {"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
        "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "a", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "b",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"}
BODY = {"name": "Daily sales", "sql": "SELECT day, sum(total) AS total FROM raw.orders "
                                      "GROUP BY day", "schema": "mart", "table": "daily_sales",
        "mode": "overwrite"}


@pytest.fixture
def api(setup):
    """A client whose platform has a lakehouse, with the default Lakehouse destination
    (schema 'raw') that connections load into."""
    client, db, _, source, dest = setup
    settings = Settings.from_env(LAKE)
    client.app.state.settings = settings
    ensure_default(db, settings)
    return client, db, source, dest


def create(client, **changes):
    return client.post("/api/transformations", json=BODY | changes)


def fields(response) -> dict:
    return response.json()["detail"]["fields"]


def test_create_read_update_delete(api):
    client, db, _, _ = api
    made = create(client, name="  Daily   sales ", keys=["id", "id"])
    assert made.status_code == 201
    view = made.json()
    assert view["name"] == "Daily sales" and view["target"] == "mart.daily_sales"
    assert view["mode"] == "overwrite" and view["keys"] == []  # keys only matter for merge
    assert view["schedule"] == {"kind": "manual"} and view["nextRunAt"] is None
    assert view["afterConnection"] is None and view["lastRun"] is None and not view["paused"]

    assert client.get("/api/transformations").json()[0]["id"] == view["id"]
    updated = client.put(f"/api/transformations/{view['id']}", json=BODY | {
        "mode": "merge", "keys": ["day", "day", "region"], "table": "sales_by_day"})
    assert updated.status_code == 200
    assert updated.json()["keys"] == ["day", "region"]  # repeats dropped, order kept
    assert updated.json()["target"] == "mart.sales_by_day"
    # Saving the same transformation again does not clash with itself.
    assert client.put(f"/api/transformations/{view['id']}", json=BODY).status_code == 200

    assert client.delete(f"/api/transformations/{view['id']}").status_code == 204
    assert client.get(f"/api/transformations/{view['id']}").status_code == 404
    assert client.delete(f"/api/transformations/{view['id']}").status_code == 404


def test_validation(api):
    client, db, _, _ = api
    # Connections load into 'raw'; a transformation there could overwrite loaded data.
    assert "Connections load tables" in fields(create(client, schema="raw"))["schema"]
    assert "reserved" in fields(create(client, schema="information_schema"))["schema"]
    assert "identify a row" in fields(create(client, mode="merge"))["keys"]
    assert "Choose a connection" in fields(create(client, afterConnectionId=999))[
        "afterConnectionId"]
    for bad in ({"schema": "Mart"}, {"table": "daily sales"}, {"table": ""}, {"mode": "upsert"},
                {"keys": ["Id"]}, {"sql": ""}, {"name": "   "}):
        assert create(client, **bad).status_code == 422, bad
    assert create(client, schedule={"kind": "every", "minutes": 0}).status_code == 422

    assert create(client).status_code == 201
    taken = create(client, name="daily SALES", table="other")
    assert taken.status_code == 409 and taken.json()["detail"]["fields"] == {
        "name": "Already used."}
    clash = create(client, name="Other")
    assert clash.status_code == 409 and "table" in fields(clash)


def test_needs_a_lakehouse(setup):
    client, _, _, _, _ = setup  # these settings have no lakehouse
    assert create(client).status_code == 409
    assert client.post("/api/transformations/1/runs").status_code == 409


def test_schedule_pause_and_resume(api):
    client, _, _, _ = api
    made = create(client, schedule={"kind": "every", "minutes": 30}).json()
    assert made["nextRunAt"] and "30 minutes" in made["scheduleText"]
    paused = client.post(f"/api/transformations/{made['id']}/pause").json()
    assert paused["paused"] and paused["nextRunAt"] is None
    assert paused["schedule"] == {"kind": "every", "minutes": 30}  # kept
    resumed = client.post(f"/api/transformations/{made['id']}/resume").json()
    assert not resumed["paused"] and resumed["nextRunAt"]
    assert client.post("/api/transformations/999/pause").status_code == 404


def test_run_now_and_the_run_history(api):
    client, db, _, _ = api
    made = create(client).json()
    started = client.post(f"/api/transformations/{made['id']}/runs")
    assert started.status_code == 201
    run = started.json()
    assert (run["kind"], run["status"], run["trigger"]) == ("transformation", "queued", "manual")
    assert run["transformationName"] == "Daily sales"
    assert client.post(f"/api/transformations/{made['id']}/runs").status_code == 409
    # While a run is active the transformation cannot be changed or deleted.
    assert client.put(f"/api/transformations/{made['id']}", json=BODY).status_code == 409
    assert client.delete(f"/api/transformations/{made['id']}").status_code == 409
    assert client.get(f"/api/transformations/{made['id']}").json()["lastRun"]["id"] == run["id"]
    assert [r["id"] for r in client.get(
        f"/api/runs?transformation={made['id']}").json()] == [run["id"]]

    client.post(f"/api/runs/{run['id']}/cancel")
    assert client.delete(f"/api/transformations/{made['id']}").status_code == 204
    with db.session() as session:
        assert session.query(Run).count() == 0  # the history goes with it


def test_following_a_connection(api):
    client, db, source, dest = api
    connection = new_connection(client, source, dest).json()
    made = create(client, afterConnectionId=connection["id"]).json()
    assert made["afterConnection"] == {"id": connection["id"], "name": connection["name"]}
    # Deleting the connection ends the link; the transformation stays.
    assert client.delete(f"/api/connections/{connection['id']}").status_code == 204
    assert client.get(f"/api/transformations/{made['id']}").json()["afterConnection"] is None
