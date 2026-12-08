"""Connections (source -> destination, selected tables, schedule). Runs are in runs.py."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select, update

from pipecrate.connectors import ConfigError
from pipecrate.db import Connection, Destination, Run, Source, Transformation, utcnow
from pipecrate.deps import AppSettings, AppVault, CurrentUser, Db, require
from pipecrate.routes.connectors import DESTINATIONS, SOURCES, discover_source
from pipecrate.routes.runs import ACTIVE, run_view
from pipecrate.schedule import describe, parse_schedule, upcoming
from pipecrate.scheduler import planned
from pipecrate.sources import SourceReadError

router = APIRouter(prefix="/api", dependencies=[Depends(require("editor"))])
MAX_TABLES = 500


FIELD_NAME = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_:]{0,99}$")]


class TableOptions(BaseModel):
    """Per-table settings of some sources; each source lists those it takes
    (`table_options`). Spreadsheets: startCell, types, dates. GA4: startDate, and
    dimensions and metrics for a custom report."""

    startCell: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
    types: Literal["text", "auto"] | None = None
    dates: Literal["dmy", "mdy"] | None = None
    startDate: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    dimensions: list[FIELD_NAME] | None = Field(default=None, max_length=9)
    metrics: list[FIELD_NAME] | None = Field(default=None, max_length=10)


class TableSync(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    mode: Literal["full", "append", "merge"]
    cursor: str | None = Field(default=None, max_length=128)
    # Update by key (spreadsheet-like sources): the columns that identify a row.
    key: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list, max_length=5)
    options: TableOptions | None = None

    @model_validator(mode="after")
    def _cursor(self) -> "TableSync":
        if self.mode == "full":
            self.cursor, self.key = None, []
        elif self.mode == "merge" and self.key:
            self.key = list(dict.fromkeys(self.key))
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
    schedule: dict | None = None

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value


class RunIn(BaseModel):
    fullReload: bool = False


class ScheduleIn(BaseModel):
    schedule: dict | None = None


def _parse_config(raw: dict) -> dict:
    try:
        config = ConnectionConfig.model_validate(raw).model_dump(by_alias=True)
        for table in config["tables"]:  # keep database tables as {name, mode, cursor}
            if not table["key"]:
                del table["key"]
            options = {k: v for k, v in (table.pop("options") or {}).items() if v is not None}
            if options:
                table["options"] = options
        return config
    except ValidationError as exc:
        fields: dict[str, str] = {}
        for error in exc.errors():
            key = str(error["loc"][0]) if error["loc"] else "tables"
            fields.setdefault(key, error["msg"].removeprefix("Value error, "))
        if "tablePrefix" in fields:
            fields["tablePrefix"] = "Use lowercase letters, digits and _ (up to 32)."
        raise HTTPException(422, {"message": "Some fields need attention.",
                                  "fields": ConfigError(fields).fields}) from exc


def check_schedule(raw: dict | None, settings) -> dict:
    try:
        return parse_schedule(raw, settings.tz)
    except ConfigError as exc:
        raise HTTPException(422, {"message": "Some fields need attention.",
                                  "fields": exc.fields}) from exc


def _view(session, row: Connection, settings) -> dict:
    source = session.get(Source, row.source_id)
    destination = session.get(Destination, row.destination_id)
    last = session.scalar(select(Run).where(Run.connection_id == row.id)
                          .order_by(Run.id.desc()).limit(1))
    return {"id": row.id, "name": row.name, "config": row.config,
            "source": {"id": source.id, "name": source.name, "type": source.type},
            "destination": {"id": destination.id, "name": destination.name,
                            "type": destination.type,
                            "schema": destination.config.get("schema")},
            "schedule": row.schedule or {"kind": "manual"},
            "scheduleText": describe(row.schedule), "paused": row.paused,
            "timezone": settings.timezone,
            "nextRunAt": row.next_run_at.isoformat() if row.next_run_at else None,
            "createdAt": row.created_at.isoformat(), "updatedAt": row.updated_at.isoformat(),
            "lastRun": run_view(last) if last else None}


def _get(session, connection_id: int) -> Connection:
    row = session.get(Connection, connection_id)
    if row is None:
        raise HTTPException(404, "Connection not found.")
    return row


def _check_refs(session, body: ConnectionIn, config: dict) -> None:
    fields = {}
    source = session.get(Source, body.sourceId)
    if source is None:
        fields["sourceId"] = "Choose a source."
    else:
        kind = SOURCES.types().get(source.type)
        keyed = getattr(kind, "keyed", False)
        labels = {"full": "Replace", "append": "Append", "merge": "Update by key" if keyed
                  else "Upsert"}
        tables = config["tables"]
        if kind is not None and any(table["mode"] not in kind.sync_modes for table in tables):
            fields["tables"] = (f"{kind.title} supports "
                                f"{' and '.join(labels[m] for m in kind.sync_modes)}.")
        elif keyed and any(t["mode"] == "merge" and not t.get("key") for t in tables):
            fields["tables"] = "Update by key needs the key column(s) of each table."
        elif not keyed and any(t.get("key") for t in tables):
            fields["tables"] = f"{kind.title if kind else 'This source'} reads keys from the " \
                               "source."
        elif (not keyed and not getattr(kind, "incremental_files", False)
              and any(t["mode"] != "full" and not t.get("cursor") for t in tables)):
            fields["tables"] = "Choose a cursor column for incremental sync."
        else:
            allowed = set(getattr(kind, "table_options", ()))
            extra = sorted({k for t in tables for k in t.get("options", {}) if k not in allowed})
            if extra:
                fields["tables"] = f"{kind.title if kind else 'This source'} has no table " \
                                   f"option {', '.join(extra)}."
    destination = session.get(Destination, body.destinationId)
    if destination is None:
        fields["destinationId"] = "Choose a destination."
    elif "tables" not in fields:
        kind = DESTINATIONS.types().get(destination.type)
        modes = getattr(kind, "sync_modes", None)
        if modes and any(table["mode"] not in modes for table in config["tables"]):
            fields["tables"] = f"{kind.title} supports Replace and Append."
    if fields:
        raise HTTPException(422, {"message": "Some fields need attention.", "fields": fields})


def _check_with_source(db, vault, body: ConnectionIn, config: dict) -> None:
    """Let a source check its tables against the provider (GA4 custom reports), outside
    any database transaction."""
    with db.session() as session:
        source = session.get(Source, body.sourceId)
        if source is None:
            return
        kind = SOURCES.types().get(source.type)
        if not hasattr(kind, "check_tables"):
            return
        source_config = dict(source.config)
        secret = vault.decrypt(source.secret) if source.secret else None
    try:
        kind.check_tables(source_config, secret, config["schema"], config["tables"])
    except (SourceReadError, ConfigError) as exc:
        message = str(exc) if isinstance(exc, SourceReadError) else \
            "; ".join(exc.fields.values())
        raise HTTPException(422, {"message": "Some fields need attention.",
                                  "fields": {"tables": message}}) from exc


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
def list_connections(db: Db, settings: AppSettings):
    with db.session() as session:
        rows = session.scalars(select(Connection).order_by(func.lower(Connection.name)))
        return [_view(session, r, settings) for r in rows]


@router.get("/connections/options")
def connection_options(db: Db):
    def options(session, kind):
        types = kind.types()
        rows = session.scalars(select(kind.model).order_by(func.lower(kind.model.name)))
        return [{"id": row.id, "name": row.name, "type": row.type,
                 "typeTitle": types[row.type].title if row.type in types else row.type,
                 "schema": row.config.get("schema") if kind is DESTINATIONS else None,
                 **({"supportedModes": types[row.type].sync_modes}
                    if kind is DESTINATIONS and getattr(types.get(row.type), "sync_modes", None)
                    else {})}
                for row in rows]

    with db.session() as session:
        return {"sources": options(session, SOURCES),
                "destinations": options(session, DESTINATIONS)}


@router.get("/connections/sources/{source_id}/discover")
def discover_connection_source(source_id: int, db: Db, vault: AppVault, user: CurrentUser,
                               schema: str | None = Query(default=None, max_length=128)):
    return discover_source(source_id, schema, db, vault, show_details=user.is_admin)


@router.get("/connections/{connection_id}")
def get_connection(connection_id: int, db: Db, settings: AppSettings):
    with db.session() as session:
        return _view(session, _get(session, connection_id), settings)


@router.post("/connections", status_code=201)
def create_connection(body: ConnectionIn, db: Db, settings: AppSettings,
                      vault: AppVault):
    config = _parse_config(body.config)
    schedule = check_schedule(body.schedule, settings)
    with db.session() as session:
        _check_refs(session, body, config)
        _check_name(session, body.name)
    _check_with_source(db, vault, body, config)
    with db.session() as session:
        row = Connection(name=body.name, source_id=body.sourceId,
                         destination_id=body.destinationId, config=config, schedule=schedule,
                         paused=False)
        row.next_run_at = planned(row, utcnow(), settings.tz)
        session.add(row)
        session.flush()
        return _view(session, row, settings)


@router.put("/connections/{connection_id}")
def update_connection(connection_id: int, body: ConnectionIn, db: Db, settings: AppSettings,
                      vault: AppVault):
    config = _parse_config(body.config)
    schedule = check_schedule(body.schedule, settings)
    with db.session() as session:
        _get(session, connection_id)
        _check_refs(session, body, config)
    _check_with_source(db, vault, body, config)
    with db.session() as session:
        row = _get(session, connection_id)
        _check_name(session, body.name, exclude=row.id)
        if _active_run(session, row.id):
            raise HTTPException(409, "A run is in progress. Wait for it to finish, then save.")
        row.name, row.source_id, row.destination_id = body.name, body.sourceId, body.destinationId
        row.config, row.schedule, row.updated_at = config, schedule, utcnow()
        row.next_run_at = planned(row, utcnow(), settings.tz)
        return _view(session, row, settings)


@router.post("/connections/{connection_id}/pause")
def pause_connection(connection_id: int, db: Db, settings: AppSettings):
    """Stop scheduled runs (the schedule is kept). Run now still works."""
    with db.session() as session:
        row = _get(session, connection_id)
        row.paused, row.next_run_at = True, None
        return _view(session, row, settings)


@router.post("/connections/{connection_id}/resume")
def resume_connection(connection_id: int, db: Db, settings: AppSettings):
    with db.session() as session:
        row = _get(session, connection_id)
        row.paused = False
        row.next_run_at = planned(row, utcnow(), settings.tz)
        return _view(session, row, settings)


@router.post("/schedules/preview")
def preview_schedule(body: ScheduleIn, settings: AppSettings):
    """Check a schedule and list its next run times, for the editor."""
    schedule = check_schedule(body.schedule, settings)
    times = upcoming(schedule, utcnow(), settings.tz, 5)
    return {"schedule": schedule, "text": describe(schedule), "timezone": settings.timezone,
            "next": [t.isoformat() for t in times]}


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: int, db: Db):
    with db.session() as session:
        row = _get(session, connection_id)
        if _active_run(session, row.id):
            raise HTTPException(409, "A run is in progress. Wait for it to finish, then delete.")
        for run in session.scalars(select(Run).where(Run.connection_id == row.id)):
            session.delete(run)
        # Transformations that followed it keep running on their own schedule. Cleared here
        # rather than left to the foreign key, so a reused id can never revive the link.
        session.execute(update(Transformation)
                        .where(Transformation.after_connection_id == row.id)
                        .values(after_connection_id=None))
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
