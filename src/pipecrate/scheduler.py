"""Queue scheduled runs. Called by the runner on every tick.

Connections and transformations are scheduled the same way. Each scheduled one stores
`next_run_at`. When it is due, a run is queued (trigger
"schedule") and the next time is computed from now, so a long outage causes one catch-up
run, not a burst. If it is still running, the slot is recorded as a skipped run (once per
active run, so a long run does not fill the history with skips).

A transformation can also follow a connection (`after_connection_id`): when a run of that
connection succeeds, the transformation is queued (enqueue_after). Only one queued run is
kept, so several quick loads give one transformation run; a run already in progress does
not count, since it may have read the data before the new load.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from pipecrate.db import Connection, Database, Run, Transformation
from pipecrate.schedule import next_run

ACTIVE = ("queued", "running")
SKIPPED = "Skipped: the previous run was still in progress."


def planned(connection: Connection, now: datetime, tz: ZoneInfo) -> datetime | None:
    """The next scheduled time for a connection's current settings."""
    if connection.paused:
        return None
    return next_run(connection.schedule, now, tz)


# What can be scheduled, and the Run column that points at it.
OWNERS = ((Connection, "connection_id"), (Transformation, "transformation_id"))


def refresh(db: Database, now: datetime, tz: ZoneInfo) -> None:
    """On startup: recompute future times (the timezone may have changed). Past-due times are
    kept so the missed slot still runs once."""
    with db.session() as session:
        for model, _ in OWNERS:
            for owner in session.scalars(select(model)):
                if owner.next_run_at is None or owner.next_run_at > now:
                    owner.next_run_at = planned(owner, now, tz)


def enqueue_due(db: Database, now: datetime, tz: ZoneInfo) -> list[int]:
    """Queue (or skip) every connection and transformation whose time has come. Returns the
    new run IDs."""
    created: list[int] = []
    with db.session() as session:
        for model, column in OWNERS:
            due = session.scalars(select(model).where(model.next_run_at.is_not(None),
                                                      model.next_run_at <= now,
                                                      model.paused.is_(False))).all()
            for owner in due:
                mine = getattr(Run, column) == owner.id
                active = session.scalar(select(Run).where(mine, Run.status.in_(ACTIVE))
                                        .order_by(Run.id).limit(1))
                run = None
                if active is None:
                    run = Run(**{column: owner.id}, status="queued", trigger="schedule",
                              full_reload=False, created_at=now)
                elif session.scalar(select(Run.id).where(mine, Run.id > active.id,
                                                         Run.status == "skipped")
                                    .limit(1)) is None:
                    run = Run(**{column: owner.id}, status="skipped", trigger="schedule",
                              full_reload=False, created_at=now, finished_at=now,
                              error=SKIPPED)
                if run is not None:
                    session.add(run)
                    session.flush()
                    created.append(run.id)
                owner.next_run_at = planned(owner, now, tz)
    return created


def enqueue_after(db: Database, run_id: int, now: datetime) -> list[int]:
    """A connection run has ended: queue the transformations that follow it, if it
    succeeded. Returns the new run IDs."""
    created: list[int] = []
    with db.session() as session:
        run = session.get(Run, run_id)
        if run is None or run.connection_id is None or run.status != "succeeded":
            return created
        following = session.scalars(
            select(Transformation).where(Transformation.after_connection_id == run.connection_id,
                                         Transformation.paused.is_(False))
            .order_by(Transformation.id)).all()
        for transformation in following:
            queued = session.scalar(select(Run.id).where(
                Run.transformation_id == transformation.id, Run.status == "queued").limit(1))
            if queued is not None:
                continue
            follow = Run(transformation_id=transformation.id, status="queued",
                         trigger="connection", full_reload=False, created_at=now)
            session.add(follow)
            session.flush()
            created.append(follow.id)
    return created
