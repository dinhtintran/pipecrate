"""Run history, run details with the live log, and cancelling."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, func, or_, select, update

from pipecrate.db import Connection, Run, Transformation, utcnow
from pipecrate.deps import AppRunner, CurrentUser, Db, require

router = APIRouter(prefix="/api", dependencies=[Depends(require("editor"))])
ACTIVE = ("queued", "running")
STATUSES = ("running", "succeeded", "skipped", "failed", "cancelled")  # queued counts as running


def run_view(run: Run, connection_name: str | None = None,
             transformation_name: str | None = None) -> dict:
    duration = None
    if run.started_at and run.finished_at:
        duration = round((run.finished_at - run.started_at).total_seconds(), 1)
    return {"id": run.id, "kind": "connection" if run.connection_id else "transformation",
            "connectionId": run.connection_id, "connectionName": connection_name,
            "transformationId": run.transformation_id,
            "transformationName": transformation_name,
            "status": run.status, "trigger": run.trigger, "fullReload": run.full_reload,
            "createdAt": run.created_at.isoformat(),
            "startedAt": run.started_at.isoformat() if run.started_at else None,
            "finishedAt": run.finished_at.isoformat() if run.finished_at else None,
            "durationSeconds": duration, "rowsLoaded": run.rows_loaded,
            "tables": run.tables or {}, "error": run.error}


@router.get("/runs")
def list_runs(db: Db, connection: int | None = Query(default=None),
              transformation: int | None = Query(default=None),
              limit: int = Query(default=50, ge=1, le=500)):
    with db.session() as session:
        query = (select(Run, Connection.name, Transformation.name)
                 .outerjoin(Connection, Run.connection_id == Connection.id)
                 .outerjoin(Transformation, Run.transformation_id == Transformation.id))
        if connection is not None:
            query = query.where(Run.connection_id == connection)
        if transformation is not None:
            query = query.where(Run.transformation_id == transformation)
        rows = session.execute(query.order_by(Run.id.desc()).limit(limit)).all()
        return [run_view(run, connection_name, transformation_name)
                for run, connection_name, transformation_name in rows]


@router.get("/runs/page")
def page_runs(db: Db, offset: int = Query(default=0, ge=0),
              limit: int = Query(default=25, ge=1, le=200),
              connection: int | None = Query(default=None),
              transformation: int | None = Query(default=None),
              kind: Literal["connection", "transformation"] | None = Query(default=None),
              trigger: Literal["manual", "schedule", "connection"] | None = Query(default=None),
              status: Literal["running", "succeeded", "skipped", "failed", "cancelled"] | None
              = Query(default=None),
              q: str = Query(default="", max_length=200)):
    """One page of the run history, newest first, with the total and the number of runs in
    each status (for the status filter; counted without the status filter itself)."""
    owner = func.coalesce(Connection.name, Transformation.name)
    filters = []
    if connection is not None:
        filters.append(Run.connection_id == connection)
    if transformation is not None:
        filters.append(Run.transformation_id == transformation)
    if kind == "connection":
        filters.append(Run.connection_id.is_not(None))
    elif kind == "transformation":
        filters.append(Run.transformation_id.is_not(None))
    if trigger:
        filters.append(Run.trigger == trigger)
    text = q.strip()
    if text:
        escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        filters.append(or_(owner.ilike(like, escape="\\"), Run.error.ilike(like, escape="\\"),
                           cast(Run.id, String) == text.removeprefix("#")))
    shown = func.coalesce(func.nullif(Run.status, "queued"), "running").label("shown")

    def joined(query):
        return (query.outerjoin(Connection, Run.connection_id == Connection.id)
                .outerjoin(Transformation, Run.transformation_id == Transformation.id)
                .where(*filters))

    with db.session() as session:
        counts = dict(session.execute(joined(select(shown, func.count()).select_from(Run))
                                      .group_by(shown)).all())
        query = joined(select(Run, Connection.name, Transformation.name).select_from(Run))
        if status == "running":
            query = query.where(Run.status.in_(ACTIVE))
        elif status:
            query = query.where(Run.status == status)
        total = counts.get(status, 0) if status else sum(counts.values())
        rows = session.execute(query.order_by(Run.id.desc()).offset(offset).limit(limit)).all()
        return {"runs": [run_view(run, c, t) for run, c, t in rows], "total": total,
                "statusCounts": {name: counts.get(name, 0) for name in STATUSES},
                "offset": offset, "limit": limit}


def _view(session, run: Run) -> dict:
    connection = session.get(Connection, run.connection_id) if run.connection_id else None
    transformation = session.get(Transformation, run.transformation_id) \
        if run.transformation_id else None
    return run_view(run, connection.name if connection else None,
                    transformation.name if transformation else None)


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Db, runner: AppRunner):
    with db.session() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        view, stored = _view(session, run), run.log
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
        view = _view(session, run)
    runner.terminate(run_id)  # no-op when it was still queued
    return view
