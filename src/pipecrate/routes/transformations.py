"""Transformations: a SELECT whose result is written to a lakehouse table (D-025).

Previewing a query is the SQL editor's /api/sql/query (read-only, 100 rows). Runs of a
transformation share the runs API (runs.py); this module saves them and starts runs.
"""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from pipecrate.db import Connection, Destination, Run, Transformation, utcnow
from pipecrate.deps import AppSettings, CurrentUser, Db, require
from pipecrate.routes.connections import check_schedule
from pipecrate.routes.runs import ACTIVE, run_view
from pipecrate.routes.sql import MAX_SQL
from pipecrate.schedule import describe
from pipecrate.scheduler import planned
from pipecrate.transform import IDENTIFIER

router = APIRouter(prefix="/api", dependencies=[Depends(require("editor"))])
COLUMN = r"^[a-z_][a-z0-9_]{0,127}$"  # key columns (Trino lower-cases names)
MAX_KEYS = 10
RESERVED_SCHEMAS = {"information_schema"}
NO_LAKEHOUSE = "This platform has no lakehouse configured."


class TransformationIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    sql: str = Field(min_length=1, max_length=MAX_SQL)
    schema_name: str = Field(alias="schema", pattern=IDENTIFIER)
    table: str = Field(pattern=IDENTIFIER)
    mode: Literal["overwrite", "append", "merge"]
    keys: list[str] = Field(default_factory=list, max_length=MAX_KEYS)
    schedule: dict | None = None
    afterConnectionId: int | None = None

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value

    @field_validator("keys")
    @classmethod
    def _columns(cls, keys: list[str]) -> list[str]:
        import re

        if any(not re.match(COLUMN, k) for k in keys):
            raise ValueError("Use lowercase letters, digits and _ for column names.")
        return list(dict.fromkeys(keys))  # drop repeats, keep the order


def _invalid(**fields: str):
    raise HTTPException(422, {"message": "Some fields need attention.", "fields": fields})


def _view(session, row: Transformation, settings) -> dict:
    after = session.get(Connection, row.after_connection_id) if row.after_connection_id else None
    last = session.scalar(select(Run).where(Run.transformation_id == row.id)
                          .order_by(Run.id.desc()).limit(1))
    return {"id": row.id, "name": row.name, "sql": row.sql, "schema": row.target_schema,
            "table": row.target_table, "target": f"{row.target_schema}.{row.target_table}",
            "mode": row.mode, "keys": row.keys or [],
            "schedule": row.schedule or {"kind": "manual"},
            "scheduleText": describe(row.schedule), "paused": row.paused,
            "timezone": settings.timezone,
            "nextRunAt": row.next_run_at.isoformat() if row.next_run_at else None,
            "afterConnection": {"id": after.id, "name": after.name} if after else None,
            "createdAt": row.created_at.isoformat(), "updatedAt": row.updated_at.isoformat(),
            "lastRun": run_view(last, transformation_name=row.name) if last else None}


def _get(session, transformation_id: int) -> Transformation:
    row = session.get(Transformation, transformation_id)
    if row is None:
        raise HTTPException(404, "Transformation not found.")
    return row


def _ingest_schemas(session) -> set[str]:
    """Schemas that connections write into: transformations must not share them."""
    return {d.config.get("schema") for d in session.scalars(
        select(Destination).where(Destination.type == "lakehouse"))} - {None}


def _check(session, body: TransformationIn, settings, exclude: int | None = None) -> None:
    if settings.lakehouse is None:
        raise HTTPException(409, NO_LAKEHOUSE)
    schema = body.schema_name
    if schema in RESERVED_SCHEMAS:
        _invalid(schema="This schema is reserved. Choose another.")
    if schema in _ingest_schemas(session):
        _invalid(schema="Connections load tables into this schema. Choose another one, "
                        "for example 'mart'.")
    if body.mode == "merge" and not body.keys:
        _invalid(keys="Choose the column(s) that identify a row.")
    if body.afterConnectionId is not None \
            and session.get(Connection, body.afterConnectionId) is None:
        _invalid(afterConnectionId="Choose a connection.")
    clash = select(Transformation.id).where(Transformation.target_schema == schema,
                                            Transformation.target_table == body.table)
    named = select(Transformation.id).where(func.lower(Transformation.name) == body.name.lower())
    if exclude is not None:
        clash, named = (q.where(Transformation.id != exclude) for q in (clash, named))
    if session.scalar(named) is not None:
        raise HTTPException(409, {"message": "That name is already used.",
                                  "fields": {"name": "Already used."}})
    if session.scalar(clash) is not None:
        raise HTTPException(409, {"message": "Another transformation writes this table.",
                                  "fields": {"table": "Another transformation writes this "
                                                      "table."}})


def _active_run(session, transformation_id: int) -> Run | None:
    return session.scalar(select(Run).where(Run.transformation_id == transformation_id,
                                            Run.status.in_(ACTIVE)).limit(1))


def _assign(row: Transformation, body: TransformationIn, schedule: dict, settings) -> None:
    row.name, row.sql = body.name, body.sql
    row.target_schema, row.target_table, row.mode = body.schema_name, body.table, body.mode
    row.keys = body.keys if body.mode == "merge" else []
    row.schedule, row.after_connection_id = schedule, body.afterConnectionId
    row.updated_at = utcnow()
    row.next_run_at = planned(row, utcnow(), settings.tz)


@router.get("/transformations")
def list_transformations(db: Db, settings: AppSettings):
    with db.session() as session:
        rows = session.scalars(select(Transformation).order_by(func.lower(Transformation.name)))
        return [_view(session, r, settings) for r in rows]


@router.get("/transformations/{transformation_id}")
def get_transformation(transformation_id: int, db: Db, settings: AppSettings):
    with db.session() as session:
        return _view(session, _get(session, transformation_id), settings)


@router.post("/transformations", status_code=201)
def create_transformation(body: TransformationIn, db: Db, settings: AppSettings,
                          user: CurrentUser):
    schedule = check_schedule(body.schedule, settings)
    with db.session() as session:
        _check(session, body, settings)
        row = Transformation(created_by=user.id, paused=False)
        _assign(row, body, schedule, settings)
        session.add(row)
        session.flush()
        return _view(session, row, settings)


@router.put("/transformations/{transformation_id}")
def update_transformation(transformation_id: int, body: TransformationIn, db: Db,
                          settings: AppSettings):
    schedule = check_schedule(body.schedule, settings)
    with db.session() as session:
        row = _get(session, transformation_id)
        _check(session, body, settings, exclude=row.id)
        if _active_run(session, row.id):
            raise HTTPException(409, "A run is in progress. Wait for it to finish, then save.")
        _assign(row, body, schedule, settings)
        return _view(session, row, settings)


@router.post("/transformations/{transformation_id}/pause")
def pause_transformation(transformation_id: int, db: Db, settings: AppSettings):
    """Stop scheduled and after-connection runs. Run now still works."""
    with db.session() as session:
        row = _get(session, transformation_id)
        row.paused, row.next_run_at = True, None
        return _view(session, row, settings)


@router.post("/transformations/{transformation_id}/resume")
def resume_transformation(transformation_id: int, db: Db, settings: AppSettings):
    with db.session() as session:
        row = _get(session, transformation_id)
        row.paused = False
        row.next_run_at = planned(row, utcnow(), settings.tz)
        return _view(session, row, settings)


@router.delete("/transformations/{transformation_id}", status_code=204)
def delete_transformation(transformation_id: int, db: Db):
    """Deletes the transformation and its run history. The table it wrote stays."""
    with db.session() as session:
        row = _get(session, transformation_id)
        if _active_run(session, row.id):
            raise HTTPException(409, "A run is in progress. Wait for it to finish, then delete.")
        for run in session.scalars(select(Run).where(Run.transformation_id == row.id)):
            session.delete(run)
        session.delete(row)
    return Response(status_code=204)


@router.post("/transformations/{transformation_id}/runs", status_code=201)
def start_run(transformation_id: int, db: Db, settings: AppSettings):
    if settings.lakehouse is None:
        raise HTTPException(409, NO_LAKEHOUSE)
    with db.session() as session:
        row = _get(session, transformation_id)
        if _active_run(session, row.id):
            raise HTTPException(409, "This transformation is already running.")
        run = Run(transformation_id=row.id, status="queued", trigger="manual")
        session.add(run)
        session.flush()
        return run_view(run, transformation_name=row.name)
