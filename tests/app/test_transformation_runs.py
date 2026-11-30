"""Runs that belong to a transformation: history, cancelling, failure messages, the worker,
schedules and running after a connection."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from pipecrate import scheduler, transform, worker
from pipecrate.db import Run, Transformation, utcnow
from pipecrate.notifier import Notifier
from pipecrate.runner import Runner
from pipecrate.settings import Settings

from app_helpers import (  # noqa: F401 - app_parts, setup are fixtures
    FakeProcess,
    app_parts,
    new_connection,
    queue_run,
    setup,
)

LAKE = {"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
        "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "a", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "b",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080"}


def add_transformation(db, name="Daily sales", table="daily_sales") -> int:
    with db.session() as session:
        row = Transformation(name=name, sql="SELECT 1 AS n", target_schema="mart",
                             target_table=table, mode="overwrite", keys=[])
        session.add(row)
        session.flush()
        return row.id


def add_run(db, transformation_id: int, status="queued", **fields) -> int:
    with db.session() as session:
        run = Run(transformation_id=transformation_id, status=status, trigger="schedule",
                  **fields)
        session.add(run)
        session.flush()
        return run.id


def test_a_run_has_exactly_one_owner(setup):
    client, db, _, source, dest = setup
    connection = new_connection(client, source, dest).json()["id"]
    transformation = add_transformation(db)
    with pytest.raises(IntegrityError), db.session() as session:
        session.add(Run(status="queued"))  # neither
    with pytest.raises(IntegrityError), db.session() as session:
        session.add(Run(connection_id=connection, transformation_id=transformation))  # both


def test_two_transformations_cannot_write_one_table(app_parts):
    _, db, _ = app_parts
    add_transformation(db)
    with pytest.raises(IntegrityError):
        add_transformation(db, name="Other", table="daily_sales")
    add_transformation(db, name="Other", table="other")


def test_run_history_lists_both_kinds(setup):
    client, db, _, source, dest = setup
    connection = new_connection(client, source, dest).json()["id"]
    transformation = add_transformation(db)
    connection_run = queue_run(db, connection)
    transformation_run = add_run(db, transformation)

    listed = client.get("/api/runs").json()
    by_id = {r["id"]: r for r in listed}
    assert by_id[connection_run]["kind"] == "connection"
    assert by_id[connection_run]["connectionName"] == "Shop to warehouse"
    assert by_id[connection_run]["transformationId"] is None
    assert by_id[transformation_run]["kind"] == "transformation"
    assert by_id[transformation_run]["transformationName"] == "Daily sales"
    assert by_id[transformation_run]["connectionId"] is None

    only = client.get(f"/api/runs?transformation={transformation}").json()
    assert [r["id"] for r in only] == [transformation_run]
    only = client.get(f"/api/runs?connection={connection}").json()
    assert [r["id"] for r in only] == [connection_run]

    detail = client.get(f"/api/runs/{transformation_run}").json()
    assert detail["transformationName"] == "Daily sales" and detail["log"] == ""


def test_cancel_a_queued_transformation_run(setup):
    client, db, _, _, _ = setup
    run = add_run(db, add_transformation(db))
    cancelled = client.post(f"/api/runs/{run}/cancel").json()
    assert cancelled["status"] == "cancelled" and cancelled["kind"] == "transformation"
    assert client.post(f"/api/runs/{run}/cancel").status_code == 409


def test_failure_messages_name_the_transformation(app_parts):
    _, db, settings = app_parts
    notifier = Notifier(settings, db)
    transformation = add_transformation(db)
    ok = add_run(db, transformation, "succeeded", finished_at=utcnow(), rows_loaded=3)
    assert notifier.message_for(ok) is None  # first success: nothing to say
    failed = add_run(db, transformation, "failed", finished_at=utcnow(),
                     error="Table 'raw.orders' does not exist")
    message = notifier.message_for(failed)
    assert message.subject == "PipeCrate: Daily sales failed"
    assert 'Transformation "Daily sales" failed.' in message.text
    assert "does not exist" in message.text
    again = add_run(db, transformation, "failed", finished_at=utcnow(), error="still broken")
    assert notifier.message_for(again) is None  # one message per streak
    fixed = add_run(db, transformation, "succeeded", finished_at=utcnow(), rows_loaded=1)
    message = notifier.message_for(fixed)
    assert message.ok and "wrote 1 row." in message.text


def test_streaks_are_tracked_per_owner(setup):
    client, db, settings, source, dest = setup
    notifier = Notifier(settings, db)
    connection = new_connection(client, source, dest).json()["id"]
    transformation = add_transformation(db)
    with db.session() as session:
        broken = Run(connection_id=connection, status="failed", error="x",
                     finished_at=utcnow())
        session.add(broken)
    # A failure of the connection does not make the transformation's first failure a repeat.
    failed = add_run(db, transformation, "failed", finished_at=utcnow(), error="boom")
    assert notifier.message_for(failed) is not None


# -- worker ---------------------------------------------------------------------------

@pytest.fixture
def lake(monkeypatch):
    """Settings with a lakehouse, and a Trino that is never reached."""
    monkeypatch.setattr("pipecrate.lakehouse.ensure_warehouse", lambda lake: False)
    monkeypatch.setattr(transform, "connect", lambda lake: object())
    return Settings.from_env(LAKE)


def run_row(db, run_id) -> Run:
    with db.session() as session:
        return session.get(Run, run_id)


def test_worker_runs_a_transformation(app_parts, lake, monkeypatch):
    _, db, _ = app_parts
    run_id = add_run(db, add_transformation(db))
    seen = []
    monkeypatch.setattr(transform, "execute", lambda trino, plan: seen.append(plan) or 7)
    assert worker.execute(run_id, lake, db) == "succeeded"
    run = run_row(db, run_id)
    assert (run.status, run.rows_loaded, run.tables) == ("succeeded", 7, {"mart.daily_sales": 7})
    assert run.started_at and run.finished_at and run.error is None
    [plan] = seen
    assert (plan.sql, plan.schema, plan.table, plan.mode) == (
        "SELECT 1 AS n", "mart", "daily_sales", "overwrite")


def test_worker_records_why_a_transformation_failed(app_parts, lake, monkeypatch):
    _, db, _ = app_parts
    run_id = add_run(db, add_transformation(db))

    def fail(trino, plan):
        raise transform.TransformError("Table 'raw.orders' does not exist (line 1, column 15)")

    monkeypatch.setattr(transform, "execute", fail)
    assert worker.execute(run_id, lake, db) == "failed"
    run = run_row(db, run_id)
    assert run.status == "failed" and run.error.startswith("Table 'raw.orders' does not exist")


def test_worker_fails_a_transformation_without_a_lakehouse(app_parts):
    _, db, settings = app_parts  # these settings have no lakehouse
    run_id = add_run(db, add_transformation(db))
    assert worker.execute(run_id, settings, db) == "failed"
    assert "no lakehouse" in run_row(db, run_id).error


def test_worker_leaves_a_cancelled_transformation_cancelled(app_parts, lake, monkeypatch):
    client, db, _ = app_parts
    run_id = add_run(db, add_transformation(db))

    def stop(trino, plan):
        # The API marks the run cancelled, then SIGTERM turns into Cancelled in the worker.
        client.post(f"/api/runs/{run_id}/cancel")
        raise worker.Cancelled()

    monkeypatch.setattr(transform, "execute", stop)
    assert worker.execute(run_id, lake, db) == "cancelled"
    assert run_row(db, run_id).status == "cancelled"


# -- schedules ------------------------------------------------------------------------

def due(db, transformation_id, **fields):
    with db.session() as session:
        row = session.get(Transformation, transformation_id)
        row.schedule = {"kind": "every", "minutes": 15}
        row.next_run_at = utcnow() - timedelta(hours=1)
        for name, value in fields.items():
            setattr(row, name, value)


def test_scheduler_queues_transformations_and_skips_while_one_is_active(app_parts):
    _, db, settings = app_parts
    ready = add_transformation(db)
    paused = add_transformation(db, name="Paused", table="paused")
    due(db, ready)
    due(db, paused, paused=True)
    [run_id] = scheduler.enqueue_due(db, utcnow(), settings.tz)
    run = run_row(db, run_id)
    assert (run.transformation_id, run.connection_id, run.trigger) == (ready, None, "schedule")
    assert scheduler.enqueue_due(db, utcnow(), settings.tz) == []  # one catch-up, not a burst
    with db.session() as session:
        assert session.get(Transformation, ready).next_run_at > utcnow()
        assert session.get(Transformation, paused).next_run_at < utcnow()  # paused: untouched
    due(db, ready)  # due again while the first run is still queued
    [skipped] = scheduler.enqueue_due(db, utcnow(), settings.tz)
    assert run_row(db, skipped).status == "skipped"


def test_refresh_keeps_a_missed_transformation_slot(app_parts):
    _, db, settings = app_parts
    missed = add_transformation(db)
    due(db, missed)
    scheduler.refresh(db, utcnow(), settings.tz)
    created = scheduler.enqueue_due(db, utcnow(), settings.tz)
    assert [run_row(db, r).transformation_id for r in created] == [missed]


# -- running after a connection -------------------------------------------------------

def connection_run(db, connection_id, status) -> int:
    run_id = queue_run(db, connection_id)
    with db.session() as session:
        session.get(Run, run_id).status = status
    return run_id


def test_a_successful_connection_run_queues_the_transformations_that_follow(setup):
    client, db, _, source, dest = setup
    connection = new_connection(client, source, dest).json()["id"]
    other = new_connection(client, source, dest, name="Other").json()["id"]
    follower = add_transformation(db)
    paused = add_transformation(db, name="Paused", table="paused")
    elsewhere = add_transformation(db, name="Elsewhere", table="elsewhere")
    with db.session() as session:
        session.get(Transformation, follower).after_connection_id = connection
        session.get(Transformation, paused).after_connection_id = connection
        session.get(Transformation, paused).paused = True
        session.get(Transformation, elsewhere).after_connection_id = other

    failed = connection_run(db, connection, "failed")
    assert scheduler.enqueue_after(db, failed, utcnow()) == []  # only success chains
    done = connection_run(db, connection, "succeeded")
    [queued] = scheduler.enqueue_after(db, done, utcnow())
    run = run_row(db, queued)
    assert (run.transformation_id, run.trigger, run.status) == (follower, "connection", "queued")

    # Another load before the transformation started: one queued run is enough.
    again = connection_run(db, connection, "succeeded")
    assert scheduler.enqueue_after(db, again, utcnow()) == []
    # A run already in progress may have read the data before this load: queue another.
    with db.session() as session:
        session.get(Run, queued).status = "running"
    [next_run] = scheduler.enqueue_after(db, again, utcnow())
    assert run_row(db, next_run).status == "queued"
    # Transformation runs never chain.
    assert scheduler.enqueue_after(db, next_run, utcnow()) == []


def test_the_runner_starts_the_follower_when_the_connection_run_ends(setup, tmp_path):
    client, db, settings, source, dest = setup
    connection = new_connection(client, source, dest).json()["id"]
    follower = add_transformation(db)
    with db.session() as session:
        session.get(Transformation, follower).after_connection_id = connection
    run_id = queue_run(db, connection)
    processes: dict[int, FakeProcess] = {}

    def launcher(started, path):
        processes[started] = FakeProcess()
        return processes[started]

    runner = Runner(settings, db, launcher=launcher, log_dir=tmp_path)
    runner.tick()
    assert list(processes) == [run_id]
    with db.session() as session:  # the worker records success, then the process exits
        session.get(Run, run_id).status = "succeeded"
    processes[run_id].code = 0
    runner.tick()
    with db.session() as session:
        [after] = session.query(Run).filter(Run.transformation_id == follower).all()
        assert (after.trigger, after.status) == ("connection", "running")  # claimed this tick
    assert after.id in processes
