"""SQL editor: browse the lakehouse, run read-only queries, and keep saved queries."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from pipecrate import sql as engine
from pipecrate.db import SavedQuery, utcnow
from pipecrate.deps import AppSettings, CurrentUser, Db, current_user

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
MAX_SQL = 100_000
SCHEMA_PATTERN = r"^[a-z_][a-z0-9_]{0,127}$"


class QueryIn(BaseModel):
    sql: str = Field(max_length=MAX_SQL)
    schema_name: str | None = Field(default=None, alias="schema", pattern=SCHEMA_PATTERN)
    limit: int = Field(default=engine.MAX_ROWS, ge=1, le=engine.MAX_ROWS)


class SavedQueryIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    sql: str = Field(min_length=1, max_length=MAX_SQL)
    schema_name: str | None = Field(default=None, alias="schema", pattern=SCHEMA_PATTERN)

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value


def _lake(settings):
    if settings.lakehouse is None:
        raise HTTPException(409, "This platform has no lakehouse configured.")
    return settings.lakehouse


def _run(work):
    try:
        return work()
    except engine.QueryError as exc:
        raise HTTPException(400, {"message": exc.message, "line": exc.line,
                                  "column": exc.column}) from exc
    except engine.EngineUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/sql/schema")
def browse(settings: AppSettings):
    lake = _lake(settings)
    return _run(lambda: engine.browse(lake))


@router.post("/sql/query")
def run_query(body: QueryIn, settings: AppSettings):
    lake = _lake(settings)
    return _run(lambda: engine.run_query(lake, body.sql, body.schema_name, body.limit))


# -- saved queries --------------------------------------------------------------------

def _view(row: SavedQuery) -> dict:
    return {"id": row.id, "name": row.name, "sql": row.sql, "schema": row.schema_name,
            "createdAt": row.created_at.isoformat(), "updatedAt": row.updated_at.isoformat()}


def _get(session, query_id: int) -> SavedQuery:
    row = session.get(SavedQuery, query_id)
    if row is None:
        raise HTTPException(404, "Query not found.")
    return row


def _check_name(session, name: str, exclude: int | None = None) -> None:
    query = select(SavedQuery.id).where(func.lower(SavedQuery.name) == name.lower())
    if exclude is not None:
        query = query.where(SavedQuery.id != exclude)
    if session.scalar(query) is not None:
        raise HTTPException(409, {"message": "That name is already used.",
                                  "fields": {"name": "Already used."}})


@router.get("/queries")
def list_queries(db: Db):
    with db.session() as session:
        rows = session.scalars(select(SavedQuery).order_by(func.lower(SavedQuery.name)))
        return [_view(r) for r in rows]


@router.get("/queries/{query_id}")
def get_query(query_id: int, db: Db):
    with db.session() as session:
        return _view(_get(session, query_id))


@router.post("/queries", status_code=201)
def create_query(body: SavedQueryIn, db: Db, user: CurrentUser):
    with db.session() as session:
        _check_name(session, body.name)
        row = SavedQuery(name=body.name, sql=body.sql, schema_name=body.schema_name,
                         created_by=user.id)
        session.add(row)
        session.flush()
        return _view(row)


@router.put("/queries/{query_id}")
def update_query(query_id: int, body: SavedQueryIn, db: Db):
    with db.session() as session:
        row = _get(session, query_id)
        _check_name(session, body.name, exclude=row.id)
        row.name, row.sql, row.schema_name = body.name, body.sql, body.schema_name
        row.updated_at = utcnow()
        return _view(row)


@router.delete("/queries/{query_id}", status_code=204)
def delete_query(query_id: int, db: Db):
    with db.session() as session:
        session.delete(_get(session, query_id))
    return Response(status_code=204)
