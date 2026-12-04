"""Notebooks: SQL and Python cells on the lakehouse.

SQL cells run like the SQL editor (read-only). Python cells run in the user's kernel for
the notebook (kernels.py); inside it, sql() calls POST /api/kernel/sql with the kernel's
token, so Python code reads the lakehouse with the same read-only access and never
reaches the SQL engine directly.
"""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
import contextlib
import json
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from pipecrate import auth, formatting
from pipecrate import sql as engine
from pipecrate.db import Notebook, User, utcnow
from pipecrate.deps import AppKernels, AppSettings, CurrentUser, Db, require
from pipecrate.kernels import GatewayError
from pipecrate.routes.sql import MAX_SQL, SCHEMA_PATTERN

router = APIRouter(prefix="/api/notebooks", dependencies=[Depends(require("editor"))])
kernel_router = APIRouter(prefix="/api/kernel")
MAX_CELLS = 300
MAX_BODY = 32 * 1024 * 1024  # bytes of a saved notebook, outputs included
KERNEL_ROWS = 100_000  # rows sql() returns to Python
UNTITLED = "Untitled notebook"
DEFAULT_SCHEMA = "raw"


class CellIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    type: Literal["sql", "python"]
    source: str = Field(max_length=MAX_SQL)
    schema_name: str | None = Field(default=None, alias="schema", pattern=SCHEMA_PATTERN)
    output: dict | None = None


class NotebookIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    cells: list[CellIn] = Field(max_length=MAX_CELLS)
    base_updated_at: str | None = Field(default=None, alias="baseUpdatedAt")

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value

    @field_validator("cells")
    @classmethod
    def _unique_ids(cls, cells: list[CellIn]) -> list[CellIn]:
        if len({c.id for c in cells}) != len(cells):
            raise ValueError("Cell ids must be unique.")
        return cells


class NewNotebook(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    cells: list[CellIn] = Field(default_factory=list, max_length=MAX_CELLS)


class RunIn(BaseModel):
    type: Literal["sql", "python"]
    source: str = Field(max_length=MAX_SQL)
    schema_name: str | None = Field(default=None, alias="schema", pattern=SCHEMA_PATTERN)


class KernelQueryIn(BaseModel):
    sql: str = Field(max_length=MAX_SQL)
    schema_name: str | None = Field(default=None, alias="schema", pattern=SCHEMA_PATTERN)


def _too_large():
    raise HTTPException(413, "This notebook is too large to save. Clear some outputs "
                             "(large tables or images) and try again.")


def _limit_body(request: Request) -> None:
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > MAX_BODY:
        _too_large()


def _cells(cells: list[CellIn]) -> list[dict]:
    return [c.model_dump(by_alias=True) for c in cells]


def _view(row: Notebook, kernels=None, user_id: int | None = None) -> dict:
    view = {"id": row.id, "name": row.name, "cells": row.cells,
            "createdAt": row.created_at.isoformat(), "updatedAt": row.updated_at.isoformat()}
    if kernels is not None:
        view["python"] = kernels.status(row.id, user_id)
    return view


def _get(session, notebook_id: int) -> Notebook:
    row = session.get(Notebook, notebook_id)
    if row is None:
        raise HTTPException(404, "Notebook not found.")
    return row


def _name_taken(session, name: str, exclude: int | None = None) -> bool:
    query = select(Notebook.id).where(func.lower(Notebook.name) == name.lower())
    if exclude is not None:
        query = query.where(Notebook.id != exclude)
    return session.scalar(query) is not None


def _free_name(session) -> str:
    name, n = UNTITLED, 1
    while _name_taken(session, name):
        n += 1
        name = f"{UNTITLED} {n}"
    return name


@router.get("")
def list_notebooks(db: Db):
    with db.session() as session:
        rows = session.scalars(select(Notebook).order_by(Notebook.updated_at.desc()))
        return [{"id": r.id, "name": r.name, "cellCount": len(r.cells),
                 "kinds": sorted({c.get("type") for c in r.cells}),
                 "updatedAt": r.updated_at.isoformat()} for r in rows]


@router.post("", status_code=201, dependencies=[Depends(_limit_body)])
def create_notebook(body: NewNotebook, db: Db, user: CurrentUser, kernels: AppKernels):
    # A new notebook starts with one SQL cell on the schema loads go to by default.
    cells = _cells(body.cells) or [{"id": secrets.token_hex(6), "type": "sql", "source": "",
                                    "schema": DEFAULT_SCHEMA, "output": None}]
    with db.session() as session:
        name = " ".join((body.name or "").split())
        if not name:
            name = _free_name(session)
        elif _name_taken(session, name):
            raise HTTPException(409, {"message": "That name is already used.",
                                      "fields": {"name": "Already used."}})
        row = Notebook(name=name, cells=cells, created_by=user.id)
        session.add(row)
        session.flush()
        return _view(row, kernels, user.id)


@router.get("/{notebook_id}")
def get_notebook(notebook_id: int, db: Db, user: CurrentUser, kernels: AppKernels):
    with db.session() as session:
        return _view(_get(session, notebook_id), kernels, user.id)


@router.put("/{notebook_id}", dependencies=[Depends(_limit_body)])
def update_notebook(notebook_id: int, body: NotebookIn, db: Db, user: CurrentUser,
                    kernels: AppKernels):
    cells = _cells(body.cells)
    if len(json.dumps(cells)) > MAX_BODY:
        _too_large()
    with db.session() as session:
        row = _get(session, notebook_id)
        if body.base_updated_at and body.base_updated_at != row.updated_at.isoformat():
            raise HTTPException(409, {"message": "This notebook was changed in another tab or "
                                                 "by someone else. Reload it to see the "
                                                 "changes.", "conflict": True})
        if _name_taken(session, body.name, exclude=row.id):
            raise HTTPException(409, {"message": "That name is already used.",
                                      "fields": {"name": "Already used."}})
        row.name, row.cells, row.updated_at = body.name, cells, utcnow()
        session.flush()
        return _view(row, kernels, user.id)


@router.delete("/{notebook_id}", status_code=204)
def delete_notebook(notebook_id: int, db: Db, kernels: AppKernels):
    with db.session() as session:
        session.delete(_get(session, notebook_id))
    if kernels.available:
        # Best effort: the gateway also stops idle kernels on its own.
        with contextlib.suppress(GatewayError):
            kernels.stop(notebook_id)
    return Response(status_code=204)


# -- running cells ---------------------------------------------------------------------

def _exists(db, notebook_id: int) -> None:
    with db.session() as session:
        _get(session, notebook_id)


@router.post("/{notebook_id}/run")
def run_cell(notebook_id: int, body: RunIn, db: Db, settings: AppSettings, user: CurrentUser,
             kernels: AppKernels):
    _exists(db, notebook_id)
    if body.type == "sql":
        return _run_sql(settings, body)
    if not kernels.available:
        raise HTTPException(409, "Python is not set up on this platform.")
    try:
        return kernels.execute(notebook_id, user.id, body.source)
    except GatewayError as exc:
        raise HTTPException(502, str(exc)) from exc


def _run_sql(settings, body: RunIn) -> dict:
    if settings.lakehouse is None:
        raise HTTPException(409, "This platform has no lakehouse configured.")
    try:
        result = engine.run_query(settings.lakehouse, body.source, body.schema_name)
    except engine.QueryError as exc:
        return {"status": "error", "elapsedMs": 0, "items": [
            {"type": "error", "ename": "Query error", "evalue": exc.message, "traceback": "",
             "line": exc.line, "column": exc.column}]}
    except engine.EngineUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"status": "ok", "elapsedMs": result["elapsedMs"], "items": [
        {"type": "table", "columns": result["columns"], "rows": result["rows"],
         "rowCount": result["rowCount"], "truncated": result["truncated"]}]}


class FormatIn(BaseModel):
    source: str = Field(max_length=formatting.MAX_SOURCE)


@router.post("/format")
def format_python(body: FormatIn):
    """The code of a Python cell, formatted (SQL is formatted in the browser)."""
    try:
        return {"source": formatting.format_python(body.source)}
    except formatting.FormatError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{notebook_id}/python")
def python_status(notebook_id: int, user: CurrentUser, kernels: AppKernels):
    return kernels.status(notebook_id, user.id)


@router.post("/{notebook_id}/python/interrupt")
def interrupt(notebook_id: int, user: CurrentUser, kernels: AppKernels):
    try:
        kernels.interrupt(notebook_id, user.id)
    except GatewayError as exc:
        raise HTTPException(502, str(exc)) from exc
    return kernels.status(notebook_id, user.id)


@router.post("/{notebook_id}/python/restart")
def restart(notebook_id: int, user: CurrentUser, kernels: AppKernels):
    """Stop the user's Python session; the next Python cell starts a fresh one."""
    if kernels.available:
        try:
            kernels.stop(notebook_id, user.id)
        except GatewayError as exc:
            raise HTTPException(502, str(exc)) from exc
    return kernels.status(notebook_id, user.id)


# -- sql() inside Python kernels -------------------------------------------------------

@kernel_router.post("/sql")
def kernel_sql(body: KernelQueryIn, settings: AppSettings, kernels: AppKernels, db: Db,
               authorization: Annotated[str, Header()] = ""):
    token = authorization.removeprefix("Bearer ").strip()
    kernel = kernels.by_token(token) if token else None
    if kernel is None:
        raise HTTPException(401, "This Python session is not connected to PipeCrate. "
                                 "Restart Python from the notebook toolbar.")
    with db.session() as session:
        user = session.get(User, kernel.user_id)
        if user is None or user.must_change_password or not auth.has_role(user, "editor"):
            raise HTTPException(403, "This Python session no longer has access to the lakehouse.")
    if settings.lakehouse is None:
        raise HTTPException(409, "This platform has no lakehouse configured.")
    try:
        return engine.run_query(settings.lakehouse, body.sql, body.schema_name,
                                limit=KERNEL_ROWS, max_rows=KERNEL_ROWS)
    except engine.QueryError as exc:
        raise HTTPException(400, {"message": exc.message, "line": exc.line,
                                  "column": exc.column}) from exc
    except engine.EngineUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
