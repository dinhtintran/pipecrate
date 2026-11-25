"""Connections (source -> destination, selected tables) and their runs."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select

from pipecrate_runtime.connectors import ConfigError
from pipecrate_runtime.db import Connection, Destination, Run, Source, utcnow
from pipecrate_runtime.deps import AppRunner, Db, current_user

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
ACTIVE = ("queued", "running")
MAX_TABLES = 500


class TableSync(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    mode: Literal["full", "append", "merge"]
    cursor: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _cursor(self) -> "TableSync":
        if self.mode == "full":
            self.cursor = None
        elif not self.cursor:
            raise ValueError(f"table {self.name}: choose a cursor column for incremental sync")
        return self


class ConnectionConfig(BaseModel):
    schema_name: str = Field(alias="schema", min_length=1, max_length=128)
    tablePrefix: str = Field(default="", pattern=r"^[a-z0-9_]{0,32}$")
    tables: list[TableSync] = Field(min_length=1, max_length=MAX_TABLES)

    @field_validator("tables")
    @classmethod
    def _unique(cls, tables: list[TableSync]) -> list[TableSync]:
        names = [t.name for t in tables]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"tables listed twice: {', '.join(duplicates)}")
        return tables


class ConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    sourceId: int
    destinationId: int
    config: dict

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value


class RunIn(BaseModel):
    fullReload: bool = False


def _parse_config(raw: dict) -> dict:
    try:
        return ConnectionConfig.model_validate(raw).model_dump(by_alias=True)
    except ValidationError as exc:
        fields: dict[str, str] = {}
        for error in exc.errors():
            key = str(error["loc"][0]) if error["loc"] else "tables"
            fields.setdefault(key, error["msg"].removeprefix("Value error, "))
        if "tablePrefix" in fields:
            fields["tablePrefix"] = "Use lowercase letters, digits and _ (up to 32)."
        raise HTTPException(422, {"message": "Some fields need attention.",
                                  "fields": ConfigError(fields).fields}) from exc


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


def _view(session, row: Connection) -> dict:
    source = session.get(Source, row.source_id)
    destination = session.get(Destination, row.destination_id)
    last = session.scalar(select(Run).where(Run.connection_id == row.id)
                          .order_by(Run.id.desc()).limit(1))
    return {"id": row.id, "name": row.name, "config": row.config,
            "source": {"id": source.id, "name": source.name, "type": source.type},
            "destination": {"id": destination.id, "name": destination.name,
                            "type": destination.type,
                            "schema": destination.config.get("schema")},
            "createdAt": row.created_at.isoformat(), "updatedAt": row.updated_at.isoformat(),
            "lastRun": run_view(last) if last else None}


def _get(session, connection_id: int) -> Connection:
    row = session.get(Connection, connection_id)
    if row is None:
        raise HTTPException(404, "Connection not found.")
    return row


def _check_refs(session, body: ConnectionIn) -> None:
    fields = {}
    if session.get(Source, body.sourceId) is None:
        fields["sourceId"] = "Choose a source."
    if session.get(Destination, body.destinationId) is None:
        fields["destinationId"] = "Choose a destination."
    if fields:
        raise HTTPException(422, {"message": "Some fields need attention.", "fields": fields})


def _check_name(session, name: str, exclude: int | None = None) -> None:
    query = select(Connection.id).where(func.lower(Connection.name) == name.lower())
    if exclude is not None:
        query = query.where(Connection.id != exclude)
    if session.scalar(query) is not None:
        raise HTTPException(409, {"message": "That name is already used.",
                                  "fields": {"name": "Already used."}})


def _active_run(session, connection_id: int) -> Run | None:
    return session.scalar(select(Run).where(Run.connection_id == connection_id,
                                            Run.status.in_(ACTIVE)).limit(1))


@router.get("/connections")
def list_connections(db: Db):
    with db.session() as session:
        rows = session.scalars(select(Connection).order_by(func.lower(Connection.name)))
        return [_view(session, r) for r in rows]


@router.get("/connections/{connection_id}")
def get_connection(connection_id: int, db: Db):
    with db.session() as session:
        return _view(session, _get(session, connection_id))


@router.post("/connections", status_code=201)
def create_connection(body: ConnectionIn, db: Db):
    config = _parse_config(body.config)
    with db.session() as session:
        _check_refs(session, body)
        _check_name(session, body.name)
        row = Connection(name=body.name, source_id=body.sourceId,
                         destination_id=body.destinationId, config=config)
        session.add(row)
        session.flush()
        return _view(session, row)


@router.put("/connections/{connection_id}")
def update_connection(connection_id: int, body: ConnectionIn, db: Db):
    config = _parse_config(body.config)
    with db.session() as session:
        row = _get(session, connection_id)
        _check_refs(session, body)
        _check_name(session, body.name, exclude=row.id)
        if _active_run(session, row.id):
            raise HTTPException(409, "A run is in progress. Wait for it to finish, then save.")
        row.name, row.source_id, row.destination_id = body.name, body.sourceId, body.destinationId
        row.config, row.updated_at = config, utcnow()
        return _view(session, row)


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: int, db: Db):
    with db.session() as session:
        row = _get(session, connection_id)
        if _active_run(session, row.id):
            raise HTTPException(409, "A run is in progress. Wait for it to finish, then delete.")
        for run in session.scalars(select(Run).where(Run.connection_id == row.id)):
            session.delete(run)
        session.delete(row)
    return Response(status_code=204)


@router.post("/connections/{connection_id}/runs", status_code=201)
def start_run(connection_id: int, body: RunIn, db: Db):
    with db.session() as session:
        row = _get(session, connection_id)
        if _active_run(session, row.id):
            raise HTTPException(409, "This connection is already running.")
        run = Run(connection_id=row.id, status="queued", trigger="manual",
                  full_reload=body.fullReload)
        session.add(run)
        session.flush()
        return run_view(run, row.name)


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

