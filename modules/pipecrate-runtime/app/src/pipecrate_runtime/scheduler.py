"""Queue scheduled runs. Called by the runner on every tick.

Each scheduled connection stores `next_run_at`. When it is due, a run is queued (trigger
"schedule") and the next time is computed from now, so a long outage causes one catch-up
run, not a burst. If the connection is still running, the slot is recorded as a skipped
run (once per active run, so a long run does not fill the history with skips).
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from pipecrate_runtime.db import Connection, Database, Run
from pipecrate_runtime.schedule import next_run

ACTIVE = ("queued", "running")
SKIPPED = "Skipped: the previous run was still in progress."


def planned(connection: Connection, now: datetime, tz: ZoneInfo) -> datetime | None:
    """The next scheduled time for a connection's current settings."""
    if connection.paused:
        return None
    return next_run(connection.schedule, now, tz)


def refresh(db: Database, now: datetime, tz: ZoneInfo) -> None:
    """On startup: recompute future times (the timezone may have changed). Past-due times are
    kept so the missed slot still runs once."""
    with db.session() as session:
        for connection in session.scalars(select(Connection)):
            if connection.next_run_at is None or connection.next_run_at > now:
                connection.next_run_at = planned(connection, now, tz)


def enqueue_due(db: Database, now: datetime, tz: ZoneInfo) -> list[int]:
    """Queue (or skip) every connection whose time has come. Returns the new run IDs."""
    created: list[int] = []
    with db.session() as session:
        due = session.scalars(select(Connection).where(Connection.next_run_at.is_not(None),
                                                       Connection.next_run_at <= now,
                                                       Connection.paused.is_(False))).all()
        for connection in due:
            active = session.scalar(select(Run).where(Run.connection_id == connection.id,
                                                      Run.status.in_(ACTIVE))
                                    .order_by(Run.id).limit(1))
            run = None
            if active is None:
                run = Run(connection_id=connection.id, status="queued", trigger="schedule",
                          full_reload=False, created_at=now)
            elif session.scalar(select(Run.id).where(Run.connection_id == connection.id,
                                                     Run.id > active.id,
                                                     Run.status == "skipped").limit(1)) is None:
                run = Run(connection_id=connection.id, status="skipped", trigger="schedule",
                          full_reload=False, created_at=now, finished_at=now, error=SKIPPED)
            if run is not None:
                session.add(run)
                session.flush()
                created.append(run.id)
            connection.next_run_at = planned(connection, now, tz)
    return created
