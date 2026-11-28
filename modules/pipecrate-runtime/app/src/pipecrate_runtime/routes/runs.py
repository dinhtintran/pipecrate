"""Run history, run details with the live log, and cancelling."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update

from pipecrate_runtime.db import Connection, Run, utcnow
from pipecrate_runtime.deps import AppRunner, CurrentUser, Db, current_user

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
ACTIVE = ("queued", "running")


def run_view(run: Run, connection_name: str | None = None) -> dict:
    duration = None
    if run.started_at and run.finished_at:
        duration = round((run.finished_at - run.started_at).total_seconds(), 1)
    return {"id": run.id, "connectionId": run.connection_id, "connectionName": connection_name,
            "status": run.status, "trigger": run.trigger, "fullReload": run.full_reload,
            "createdAt": run.created_at.isoformat(),
            "startedAt": run.started_at.isoformat() if run.started_at else None,
            "finishedAt": run.finished_at.isoformat() if run.finished_at else None,
            "durationSeconds": duration, "rowsLoaded": run.rows_loaded,
            "tables": run.tables or {}, "error": run.error}


@router.get("/runs")
def list_runs(db: Db, connection: int | None = Query(default=None),
              limit: int = Query(default=50, ge=1, le=500)):
    with db.session() as session:
        query = select(Run, Connection.name).join(Connection, Run.connection_id == Connection.id)
        if connection is not None:
            query = query.where(Run.connection_id == connection)
        rows = session.execute(query.order_by(Run.id.desc()).limit(limit)).all()
        return [run_view(run, name) for run, name in rows]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Db, runner: AppRunner):
    with db.session() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        connection = session.get(Connection, run.connection_id)
        view, stored = run_view(run, connection.name), run.log
    # The worker records its outcome a moment before the runner stores the log, so prefer
    # the live log whenever the runner still tracks the process.
    live = runner.live_log(run_id)
    return {**view, "log": live if live is not None else (stored or "")}


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, db: Db, runner: AppRunner, user: CurrentUser):
    """Cancel a queued run, or stop a running one. Rows already loaded stay loaded."""
    with db.session() as session:
        changed = session.execute(
            update(Run).where(Run.id == run_id, Run.status.in_(ACTIVE)).values(
                status="cancelled", finished_at=utcnow(),
                error=f"Cancelled by {user.username}.")).rowcount
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        if not changed:
            raise HTTPException(409, "This run has already finished.")
        session.refresh(run)
        connection = session.get(Connection, run.connection_id)
        view = run_view(run, connection.name)
    runner.terminate(run_id)  # no-op when it was still queued
    return view
