"""Schedules, pausing, the scheduler, and cancelling runs."""

from __future__ import annotations

import signal
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from pipecrate_runtime import scheduler
from pipecrate_runtime.connectors import ConfigError
from pipecrate_runtime.db import Connection, Run, utcnow
from pipecrate_runtime.runner import Runner
from pipecrate_runtime.schedule import describe, parse_schedule, upcoming
from pipecrate_runtime.worker import execute

from runtime_helpers import (  # noqa: F401 - app_parts, setup are fixtures
    FakeProcess,
    app_parts,
    new_connection,
    queue_run,
    setup,
)

HCM = ZoneInfo("Asia/Ho_Chi_Minh")
# Wednesday 2026-11-25 10:07 in Ho Chi Minh City (UTC+7).
NOW = datetime(2026, 11, 25, 3, 7, tzinfo=UTC)


def local(times: list[datetime], tz: ZoneInfo = HCM) -> list[str]:
    return [t.astimezone(tz).strftime("%a %d %H:%M") for t in times]


# -- schedule rules -------------------------------------------------------------------

def test_every_n_minutes_and_hours_count_from_midnight():
    assert local(upcoming({"kind": "every", "minutes": 15}, NOW, HCM, 3)) == [
        "Wed 25 10:15", "Wed 25 10:30", "Wed 25 10:45"]
    assert local(upcoming({"kind": "every", "minutes": 360}, NOW, HCM, 3)) == [
        "Wed 25 12:00", "Wed 25 18:00", "Thu 26 00:00"]


def test_daily_times_on_chosen_days():
    weekdays = {"kind": "daily", "times": ["18:30", "06:00"], "days": [0, 1, 2, 3, 4]}
    assert local(upcoming(weekdays, NOW, HCM, 5)) == [
        "Wed 25 18:30", "Thu 26 06:00", "Thu 26 18:30", "Fri 27 06:00", "Fri 27 18:30"]
    assert local(upcoming(weekdays, NOW + timedelta(days=2, hours=12), HCM, 1)) == [
        "Mon 30 06:00"]  # Friday evening -> skips the weekend


@pytest.mark.parametrize(("expression", "expected"), [
    ("0 6 * * 1-5", ["Thu 26 06:00", "Fri 27 06:00", "Mon 30 06:00"]),
    ("*/20 10 * * *", ["Wed 25 10:20", "Wed 25 10:40", "Thu 26 10:00"]),
    ("0 0 1 * *", ["Tue 01 00:00", "Fri 01 00:00", "Mon 01 00:00"]),
    ("30 7 * * sun,SAT", ["Sat 28 07:30", "Sun 29 07:30", "Sat 05 07:30"]),
    ("0 9 1 * mon", ["Mon 30 09:00", "Tue 01 09:00", "Mon 07 09:00"]),  # day OR weekday
    ("@daily", ["Thu 26 00:00", "Fri 27 00:00", "Sat 28 00:00"]),
])
def test_cron_expressions(expression, expected):
    assert local(upcoming({"kind": "cron", "expression": expression}, NOW, HCM, 3)) == expected


def test_daylight_saving_gaps_are_skipped():
    berlin = ZoneInfo("Europe/Berlin")  # 2027-03-28: 02:00 -> 03:00
    after = datetime(2027, 3, 27, 12, 0, tzinfo=UTC)
    times = upcoming({"kind": "cron", "expression": "30 2 * * *"}, after, berlin, 2)
    assert local(times, berlin) == ["Mon 29 02:30", "Tue 30 02:30"]


@pytest.mark.parametrize(("raw", "message"), [
    ({"kind": "hourly"}, "Choose how often"),
    ({"kind": "every", "minutes": 7}, "listed intervals"),
    ({"kind": "daily", "times": ["6:00"]}, "HH:MM"),
    ({"kind": "daily", "times": []}, "at least 1"),
    ({"kind": "daily", "times": ["06:00"], "days": [9]}, "0 (Monday)"),
    ({"kind": "cron", "expression": "0 6 * *"}, "five fields"),
    ({"kind": "cron", "expression": "61 * * * *"}, "between 0 and 59"),
    ({"kind": "cron", "expression": "0 6 31 2 *"}, "never runs"),
    ({"kind": "cron", "expression": "* * * * *"}, "every 5 minutes"),
    ({"kind": "cron", "expression": "0 6 * * *", "x": 1}, "Extra inputs"),
])
def test_invalid_schedules_explain_themselves(raw, message):
    with pytest.raises(ConfigError) as caught:
        parse_schedule(raw, HCM)
    assert message in caught.value.fields["schedule"]


def test_descriptions():
    assert describe(None) == "Only when you press Run now"
    assert describe({"kind": "every", "minutes": 30}) == "Every 30 minutes"
    assert describe({"kind": "every", "minutes": 60}) == "Every hour"
    assert describe({"kind": "daily", "times": ["06:00"], "days": [0, 1, 2, 3, 4]}) == \
        "Mon–Fri at 06:00"
    assert describe({"kind": "daily", "times": ["06:00", "18:00"], "days": [1, 3]}) == \
        "Tue, Thu at 06:00, 18:00"
    assert parse_schedule({"kind": "cron", "expression": "  0  6 * * 1-5 "}, HCM) == \
        {"kind": "cron", "expression": "0 6 * * 1-5"}


# -- API ------------------------------------------------------------------------------

def test_connection_schedule_pause_and_resume(setup):
    client, _, _, source, dest = setup
    created = new_connection(client, source, dest,
                             schedule={"kind": "every", "minutes": 60}).json()
    assert created["scheduleText"] == "Every hour" and not created["paused"]
    next_at = datetime.fromisoformat(created["nextRunAt"])
    assert utcnow() < next_at <= utcnow() + timedelta(hours=1)

    paused = client.post(f"/api/connections/{created['id']}/pause").json()
    assert paused["paused"] and paused["nextRunAt"] is None
    assert paused["schedule"] == {"kind": "every", "minutes": 60}
    resumed = client.post(f"/api/connections/{created['id']}/resume").json()
    assert not resumed["paused"] and resumed["nextRunAt"]

    manual = new_connection(client, source, dest, name="Manual").json()
    assert manual["schedule"] == {"kind": "manual"} and manual["nextRunAt"] is None
    bad = new_connection(client, source, dest, name="Bad",
                         schedule={"kind": "cron", "expression": "nope"})
    assert bad.status_code == 422 and "five fields" in bad.json()["detail"]["fields"]["schedule"]


def test_schedule_preview(app_parts):
    client, _, _ = app_parts
    body = client.post("/api/schedules/preview",
                       json={"schedule": {"kind": "daily", "times": ["06:00"]}}).json()
    assert body["text"] == "Every day at 06:00" and body["timezone"] == "Asia/Ho_Chi_Minh"
    assert len(body["next"]) == 5
    assert all(datetime.fromisoformat(t).astimezone(HCM).hour == 6 for t in body["next"])
    bad = client.post("/api/schedules/preview", json={"schedule": {"kind": "every",
                                                                   "minutes": 1}})
    assert bad.status_code == 422


# -- scheduler ------------------------------------------------------------------------

def due_connection(client, db, source, dest, name="Due") -> int:
    connection_id = new_connection(client, source, dest, name=name,
                                   schedule={"kind": "every", "minutes": 15}).json()["id"]
    with db.session() as session:
        session.get(Connection, connection_id).next_run_at = utcnow() - timedelta(hours=3)
    return connection_id


def test_scheduler_queues_due_runs_once_and_skips_while_running(setup):
    client, db, settings, source, dest = setup
    connection_id = due_connection(client, db, source, dest)
    [run_id] = scheduler.enqueue_due(db, utcnow(), settings.tz)
    assert scheduler.enqueue_due(db, utcnow(), settings.tz) == []  # one catch-up, not a burst
    with db.session() as session:
        run = session.get(Run, run_id)
        assert (run.status, run.trigger) == ("queued", "schedule")
        connection = session.get(Connection, connection_id)
        assert connection.next_run_at > utcnow()
        connection.next_run_at = utcnow()  # due again while the first run is active

    [skipped_id] = scheduler.enqueue_due(db, utcnow(), settings.tz)
    with db.session() as session:
        session.get(Connection, connection_id).next_run_at = utcnow()
    assert scheduler.enqueue_due(db, utcnow(), settings.tz) == []  # one skip per active run
    with db.session() as session:
        skipped = session.get(Run, skipped_id)
        assert skipped.status == "skipped" and "still in progress" in skipped.error


def test_paused_connections_do_not_run_and_refresh_keeps_missed_slots(setup):
    client, db, settings, source, dest = setup
    paused_id = due_connection(client, db, source, dest, name="Paused")
    with db.session() as session:
        session.get(Connection, paused_id).paused = True
    missed_id = due_connection(client, db, source, dest, name="Missed")
    scheduler.refresh(db, utcnow(), settings.tz)
    with db.session() as session:
        assert session.get(Connection, paused_id).next_run_at < utcnow()
        assert session.get(Connection, missed_id).next_run_at < utcnow()  # still due
    created = scheduler.enqueue_due(db, utcnow(), settings.tz)
    with db.session() as session:
        assert [session.get(Run, r).connection_id for r in created] == [missed_id]


# -- cancelling -----------------------------------------------------------------------

def test_cancel_a_queued_run(setup):
    client, db, _, source, dest = setup
    connection = new_connection(client, source, dest).json()
    run = client.post(f"/api/connections/{connection['id']}/runs", json={}).json()
    cancelled = client.post(f"/api/runs/{run['id']}/cancel").json()
    assert cancelled["status"] == "cancelled" and cancelled["error"] == "Cancelled by admin."
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 409
    assert client.post("/api/runs/999/cancel").status_code == 404
    # A cancelled run does not block the next one.
    assert client.post(f"/api/connections/{connection['id']}/runs", json={}).status_code == 201


def test_cancel_a_running_run_signals_then_kills(setup, tmp_path, monkeypatch):
    client, db, settings, source, dest = setup
    connection = new_connection(client, source, dest).json()
    run_id = queue_run(db, connection["id"])
    process = FakeProcess()
    signals: list[int] = []
    runner = Runner(settings, db, launcher=lambda *a: process, log_dir=tmp_path,
                    kill=lambda proc, sig: signals.append(sig))
    runner.tick()
    client.app.state.runner = runner

    assert client.post(f"/api/runs/{run_id}/cancel").json()["status"] == "cancelled"
    assert signals == [signal.SIGTERM]
    assert runner.terminate(run_id) and signals == [signal.SIGTERM]  # asked only once

    clock = [0.0]
    monkeypatch.setattr("pipecrate_runtime.runner.time.monotonic", lambda: clock[0])
    with runner._lock:
        runner._active[run_id].kill_at = 10.0
    clock[0] = 11.0
    runner.tick()  # still alive after the grace period
    assert signals == [signal.SIGTERM, signal.SIGKILL]

    process.code = -9
    runner.tick()
    with db.session() as session:
        run = session.get(Run, run_id)
        assert run.status == "cancelled" and run.log is not None


def test_worker_leaves_cancelled_runs_alone(setup):
    client, db, settings, source, dest = setup
    connection = new_connection(client, source, dest).json()
    run_id = queue_run(db, connection["id"])
    with db.session() as session:
        session.get(Run, run_id).status = "cancelled"
    assert execute(run_id, settings, db) == "cancelled"
    with db.session() as session:
        assert session.scalar(select(Run.status).where(Run.id == run_id)) == "cancelled"
