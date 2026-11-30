"""CRUD + connection test for sources, destinations and notification channels (same rules).

Secrets are write-only: views never include them. Saving also runs the connection test
and records the result; a failing test does not block saving (the server may just be
down right now). Sources and destinations used by a connection cannot be deleted.
A channel's test checks its settings without posting a message (see routes/channels.py).
"""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from pipecrate.channels import catalog as channel_catalog
from pipecrate.channels import registry as channel_types
from pipecrate.connectors import ConfigError, TestResult, clean
from pipecrate.db import Connection, Destination, NotificationChannel, Source, utcnow
from pipecrate.deps import AppSettings, AppVault, Db, require
from pipecrate.destinations import catalog as destination_catalog
from pipecrate.destinations import registry as destination_types
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError
from pipecrate.sources import catalog as source_catalog
from pipecrate.sources import registry as source_types


class ConnectorIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    type: str = Field(min_length=1, max_length=32)
    config: dict
    secret: dict | None = None

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value


class TestIn(BaseModel):
    type: str = Field(min_length=1, max_length=32)
    config: dict
    secret: dict | None = None
    id: int | None = Field(default=None, description="Reuse this item's stored secret")


@dataclass(frozen=True)
class Kind:
    plural: str
    singular: str
    model: type
    types: Callable[[], dict[str, Any]]
    catalog: Callable[[Settings], dict]
    connection_fk: Any  # None when connections never refer to it


SOURCES = Kind("sources", "source", Source, source_types, source_catalog,
               Connection.source_id)
DESTINATIONS = Kind("destinations", "destination", Destination, destination_types,
                    destination_catalog, Connection.destination_id)
CHANNELS = Kind("channels", "channel", NotificationChannel, channel_types, channel_catalog,
                None)


def invalid(exc: ConfigError) -> HTTPException:
    return HTTPException(422, {"message": "Some fields need attention.", "fields": exc.fields})


def connector_view(kind: Kind, row) -> dict:
    found = kind.types().get(row.type)
    last = None if row.last_test_at is None else {
        "at": row.last_test_at.isoformat(), "ok": row.last_test_ok,
        "message": row.last_test_message}
    view = {"id": row.id, "name": row.name, "type": row.type,
            "typeTitle": found.title if found else row.type, "config": row.config,
            "target": found.target(row.config) if found else "",
            "hasSecret": row.secret is not None, "createdAt": row.created_at.isoformat(),
            "updatedAt": row.updated_at.isoformat(), "lastTest": last}
    if kind is CHANNELS:
        view["lastSent"] = None if row.last_sent_at is None else {
            "at": row.last_sent_at.isoformat(), "ok": row.last_send_error is None,
            "message": row.last_send_error or "Delivered."}
    return view


def discover_source(item_id: int, schema: str | None, db: Db, vault: AppVault,
                    *, show_details: bool = True):
    with db.session() as session:
        row = session.get(Source, item_id)
        if row is None:
            raise HTTPException(404, "Source not found.")
        found = source_types().get(row.type)
        if found is None:
            raise HTTPException(422, "This source type is no longer available.")
        config = dict(row.config)
        secret = vault.decrypt(row.secret) if row.secret else None
    try:
        return found.discover(config, secret, schema)
    except SourceReadError as exc:
        message = (str(exc) if show_details else
                   f"Cannot read tables from {row.name}. Ask an admin to check the source.")
        raise HTTPException(502, message) from exc
    except SQLAlchemyError as exc:
        if not show_details:
            raise HTTPException(502, f"Cannot read tables from {row.name}. Ask an admin "
                                     "to check the source.") from exc
        message = clean(str(getattr(exc, "orig", exc)), [(secret or {}).get("password")])
        raise HTTPException(502, f"Cannot read tables from {row.name}: {message}") from exc


def make_router(kind: Kind) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(require("admin"))])
    title = kind.singular.capitalize()

    def type_of(type_id: str):
        found = kind.types().get(type_id)
        if found is None:
            raise HTTPException(422, {"message": f"Unknown {kind.singular} type {type_id!r}.",
                                      "fields": {"type": "Not available."}})
        return found

    def get(session, item_id: int):
        row = session.get(kind.model, item_id)
        if row is None:
            raise HTTPException(404, f"{title} not found.")
        return row

    def name_taken(session, name: str, exclude: int | None = None) -> bool:
        query = select(kind.model.id).where(func.lower(kind.model.name) == name.lower())
        if exclude is not None:
            query = query.where(kind.model.id != exclude)
        return session.scalar(query) is not None

    def taken() -> HTTPException:
        return HTTPException(409, {"message": "That name is already used.",
                                   "fields": {"name": "Already used."}})

    def run_test(db, vault, settings, item_id: int) -> tuple[dict, TestResult]:
        # The network call happens outside any transaction.
        with db.session() as session:
            row = get(session, item_id)
            found, config = type_of(row.type), dict(row.config)
            secret = vault.decrypt(row.secret) if row.secret else None
        result = found.test(config, secret, settings)
        with db.session() as session:
            row = get(session, item_id)
            row.last_test_at, row.last_test_ok = utcnow(), result.ok
            row.last_test_message = result.message
            return connector_view(kind, row), result

    @router.get(f"/{kind.singular}-types")
    def list_types(settings: AppSettings):
        return kind.catalog(settings)

    @router.get(f"/{kind.plural}")
    def list_items(db: Db):
        with db.session() as session:
            rows = session.scalars(select(kind.model).order_by(func.lower(kind.model.name)))
            return [connector_view(kind, r) for r in rows]

    @router.get(f"/{kind.plural}/{{item_id}}")
    def get_item(item_id: int, db: Db):
        with db.session() as session:
            return connector_view(kind, get(session, item_id))

    @router.post(f"/{kind.plural}", status_code=201)
    def create_item(body: ConnectorIn, db: Db, vault: AppVault, settings: AppSettings):
        found = type_of(body.type)
        try:
            config, secret = found.parse(body.config, body.secret, None, settings)
        except ConfigError as exc:
            raise invalid(exc) from exc
        with db.session() as session:
            if name_taken(session, body.name):
                raise taken()
            row = kind.model(name=body.name, type=found.id, config=config,
                             secret=vault.encrypt(secret) if secret else None)
            session.add(row)
            session.flush()
            item_id = row.id
        view, result = run_test(db, vault, settings, item_id)
        return {**view, "test": result.view()}

    @router.put(f"/{kind.plural}/{{item_id}}")
    def update_item(item_id: int, body: ConnectorIn, db: Db, vault: AppVault,
                    settings: AppSettings):
        with db.session() as session:
            row = get(session, item_id)
            if body.type != row.type:
                raise HTTPException(422, {"message": f"The type of a {kind.singular} cannot "
                                          "change.", "fields": {"type": "Cannot change."}})
            stored = vault.decrypt(row.secret) if row.secret else None
            try:
                config, secret = type_of(row.type).parse(body.config, body.secret, stored,
                                                         settings)
            except ConfigError as exc:
                raise invalid(exc) from exc
            if name_taken(session, body.name, exclude=row.id):
                raise taken()
            row.name, row.config, row.updated_at = body.name, config, utcnow()
            row.secret = vault.encrypt(secret) if secret else None
        view, result = run_test(db, vault, settings, item_id)
        return {**view, "test": result.view()}

    @router.delete(f"/{kind.plural}/{{item_id}}", status_code=204)
    def delete_item(item_id: int, db: Db):
        with db.session() as session:
            row = get(session, item_id)
            users = [] if kind.connection_fk is None else session.scalars(
                select(Connection.name).where(kind.connection_fk == item_id)
                .order_by(Connection.name)).all()
            if users:
                raise HTTPException(409, f"Used by connection{'s' if len(users) > 1 else ''} "
                                         f"{', '.join(users)}. Delete or change "
                                         f"{'them' if len(users) > 1 else 'it'} first.")
            session.delete(row)
        return Response(status_code=204)

    @router.post(f"/{kind.plural}/{{item_id}}/test")
    def test_saved(item_id: int, db: Db, vault: AppVault, settings: AppSettings):
        view, result = run_test(db, vault, settings, item_id)
        return {**view, "test": result.view()}

    @router.post(f"/{kind.plural}/test")
    def test_unsaved(body: TestIn, db: Db, vault: AppVault, settings: AppSettings):
        """Test form values before saving. With `id`, a blank password reuses the stored one."""
        found = type_of(body.type)
        stored = None
        if body.id is not None:
            with db.session() as session:
                row = get(session, body.id)
                stored = vault.decrypt(row.secret) if row.secret else None
        try:
            config, secret = found.parse(body.config, body.secret, stored, settings)
        except ConfigError as exc:
            raise invalid(exc) from exc
        return found.test(config, secret, settings).view()

    if kind is SOURCES:
        @router.get("/sources/{item_id}/discover")
        def discover(item_id: int, db: Db, vault: AppVault,
                     schema: str | None = Query(default=None, max_length=128)):
            return discover_source(item_id, schema, db, vault)

    return router
