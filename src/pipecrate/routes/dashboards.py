"""Dashboards: pages of tiles over lakehouse tables (D-026). Queries are in charts.py."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from pipecrate import charts
from pipecrate import sql as engine
from pipecrate.db import Dashboard, DashboardTile, utcnow
from pipecrate.deps import AppSettings, CurrentUser, Db, require
from pipecrate.routes.sql import MAX_SQL

router = APIRouter(prefix="/api", dependencies=[Depends(require("viewer", "editor"))])
WIDTHS = (3, 4, 6, 8, 12)
MAX_TILES = 60


class Measure(BaseModel):
    agg: Literal["sum", "avg", "min", "max", "count", "count_distinct"]
    column: str | None = Field(default=None, max_length=128)


class SourceIn(BaseModel):
    mode: Literal["table", "sql"]
    schema_name: str | None = Field(default=None, alias="schema", max_length=128)
    table: str | None = Field(default=None, max_length=128)
    x: str | None = Field(default=None, max_length=128)
    bucket: Literal["day", "week", "month", "quarter", "year"] | None = None
    series: str | None = Field(default=None, max_length=128)
    measures: list[Measure] = Field(default_factory=list, max_length=6)
    columns: list[str] = Field(default_factory=list, max_length=50)
    sort: Literal["x", "value_desc"] = "x"
    limit: int = Field(default=1000, ge=1, le=charts.MAX_ROWS)
    sql: str | None = Field(default=None, max_length=MAX_SQL)

    def plain(self) -> dict:
        return self.model_dump(by_alias=True, exclude_none=True)


class VizIn(BaseModel):
    type: Literal["bar", "line", "area", "pie", "table", "kpi", "text"]
    stacked: bool = False
    format: Literal["number", "percent", "currency"] = "number"
    text: str = Field(default="", max_length=5000)


class TileIn(BaseModel):
    title: str = Field(default="", max_length=120)
    source: SourceIn | None = None
    viz: VizIn
    width: int = 6

    @field_validator("width")
    @classmethod
    def _width(cls, value: int) -> int:
        if value not in WIDTHS:
            raise ValueError(f"Width must be one of {WIDTHS}.")
        return value

    def checked(self) -> tuple[dict | None, dict]:
        source = self.source.plain() if self.source else None
        viz = self.viz.model_dump()
        try:
            charts.check(source, viz)
        except charts.TileError as exc:
            raise HTTPException(422, {"message": str(exc), "fields": {"source": str(exc)}}) from exc
        return source, viz


class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name is required.")
        return value


class OrderIn(BaseModel):
    tiles: list[dict] = Field(max_length=MAX_TILES)


class PreviewIn(BaseModel):
    source: SourceIn
    viz: VizIn


def _lake(settings):
    if settings.lakehouse is None:
        raise HTTPException(409, "This platform has no lakehouse configured.")
    return settings.lakehouse


def _query(work):
    try:
        return work()
    except charts.TileError as exc:
        raise HTTPException(422, {"message": str(exc)}) from exc
    except engine.QueryError as exc:
        raise HTTPException(400, {"message": exc.message, "line": exc.line,
                                  "column": exc.column}) from exc
    except engine.EngineUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc


def _tile_view(tile: DashboardTile, can_edit: bool = True) -> dict:
    source = tile.source
    if source is not None and not can_edit:
        keys = ("mode", "x", "bucket", "series", "measures") if source["mode"] == "table" \
            else ("mode",)
        source = {key: source[key] for key in keys if key in source}
    return {"id": tile.id, "title": tile.title, "source": source, "viz": tile.viz,
            "width": tile.width, "position": tile.position}


def _view(session, row: Dashboard, tiles: bool = True, can_edit: bool = True) -> dict:
    rows = session.scalars(select(DashboardTile).where(DashboardTile.dashboard_id == row.id)
                           .order_by(DashboardTile.position, DashboardTile.id)).all()
    view = {"id": row.id, "name": row.name, "description": row.description,
            "tileCount": len(rows), "createdAt": row.created_at.isoformat(),
            "updatedAt": row.updated_at.isoformat()}
    if tiles:
        view["tiles"] = [_tile_view(t, can_edit) for t in rows]
    return view


def _get(session, dashboard_id: int) -> Dashboard:
    row = session.get(Dashboard, dashboard_id)
    if row is None:
        raise HTTPException(404, "Dashboard not found.")
    return row


def _tile(session, dashboard_id: int, tile_id: int) -> DashboardTile:
    tile = session.get(DashboardTile, tile_id)
    if tile is None or tile.dashboard_id != dashboard_id:
        raise HTTPException(404, "Tile not found.")
    return tile


def _check_name(session, name: str, exclude: int | None = None) -> None:
    query = select(Dashboard.id).where(func.lower(Dashboard.name) == name.lower())
    if exclude is not None:
        query = query.where(Dashboard.id != exclude)
    if session.scalar(query) is not None:
        raise HTTPException(409, {"message": "That name is already used.",
                                  "fields": {"name": "Already used."}})


@router.get("/dashboards")
def list_dashboards(db: Db):
    with db.session() as session:
        rows = session.scalars(select(Dashboard).order_by(func.lower(Dashboard.name))).all()
        return [_view(session, r, tiles=False) for r in rows]


@router.post("/dashboards", status_code=201)
def create_dashboard(body: DashboardIn, db: Db, user: CurrentUser):
    with db.session() as session:
        _check_name(session, body.name)
        row = Dashboard(name=body.name, description=body.description, created_by=user.id)
        session.add(row)
        session.flush()
        return _view(session, row)


@router.get("/dashboards/{dashboard_id}")
def get_dashboard(dashboard_id: int, db: Db, user: CurrentUser):
    with db.session() as session:
        return _view(session, _get(session, dashboard_id), can_edit=user.role != "viewer")


@router.put("/dashboards/{dashboard_id}")
def update_dashboard(dashboard_id: int, body: DashboardIn, db: Db):
    with db.session() as session:
        row = _get(session, dashboard_id)
        _check_name(session, body.name, exclude=row.id)
        row.name, row.description, row.updated_at = body.name, body.description, utcnow()
        return _view(session, row)


@router.delete("/dashboards/{dashboard_id}", status_code=204)
def delete_dashboard(dashboard_id: int, db: Db):
    with db.session() as session:
        row = _get(session, dashboard_id)
        for tile in session.scalars(select(DashboardTile)
                                    .where(DashboardTile.dashboard_id == row.id)):
            session.delete(tile)
        session.delete(row)
    return Response(status_code=204)


@router.post("/dashboards/{dashboard_id}/tiles", status_code=201)
def add_tile(dashboard_id: int, body: TileIn, db: Db):
    source, viz = body.checked()
    with db.session() as session:
        row = _get(session, dashboard_id)
        count = session.scalar(select(func.count()).select_from(DashboardTile)
                               .where(DashboardTile.dashboard_id == row.id))
        if count >= MAX_TILES:
            raise HTTPException(409, f"A dashboard holds at most {MAX_TILES} tiles.")
        last = session.scalar(select(func.max(DashboardTile.position))
                              .where(DashboardTile.dashboard_id == row.id))
        tile = DashboardTile(dashboard_id=row.id, title=body.title.strip(), source=source,
                             viz=viz, width=body.width, position=(last or 0) + 1)
        session.add(tile)
        row.updated_at = utcnow()
        session.flush()
        return _tile_view(tile)


@router.put("/dashboards/{dashboard_id}/tiles/{tile_id}")
def update_tile(dashboard_id: int, tile_id: int, body: TileIn, db: Db):
    source, viz = body.checked()
    with db.session() as session:
        tile = _tile(session, dashboard_id, tile_id)
        tile.title, tile.source, tile.viz = body.title.strip(), source, viz
        tile.width, tile.updated_at = body.width, utcnow()
        return _tile_view(tile)


@router.delete("/dashboards/{dashboard_id}/tiles/{tile_id}", status_code=204)
def delete_tile(dashboard_id: int, tile_id: int, db: Db):
    with db.session() as session:
        session.delete(_tile(session, dashboard_id, tile_id))
    return Response(status_code=204)


@router.put("/dashboards/{dashboard_id}/order")
def order_tiles(dashboard_id: int, body: OrderIn, db: Db):
    """Set the order (and optionally the width) of the tiles: [{"id", "width"?}, ...]."""
    with db.session() as session:
        row = _get(session, dashboard_id)
        for position, item in enumerate(body.tiles, start=1):
            tile = _tile(session, row.id, int(item.get("id", 0)))
            tile.position = position
            if "width" in item:
                if item["width"] not in WIDTHS:
                    raise HTTPException(422, f"Width must be one of {WIDTHS}.")
                tile.width = item["width"]
        row.updated_at = utcnow()
        return _view(session, row)


@router.get("/dashboards/{dashboard_id}/tiles/{tile_id}/data")
def tile_data(dashboard_id: int, tile_id: int, db: Db, settings: AppSettings, user: CurrentUser,
              refresh: bool = Query(default=False)):
    with db.session() as session:
        tile = _tile(session, dashboard_id, tile_id)
        source = tile.source
    if source is None:
        raise HTTPException(409, "This tile has no data.")
    lake = _lake(settings)
    try:
        result = _query(lambda: charts.data(db, lake, tile_id, source, refresh))
    except HTTPException as exc:
        if user.role == "viewer":
            raise HTTPException(exc.status_code, "This tile could not load. Ask an editor "
                                 "to check its query.") from exc
        raise
    if user.role == "viewer":
        result.pop("sql", None)
    return result


@router.post("/tiles/preview")
def preview_tile(body: PreviewIn, settings: AppSettings):
    source = body.source.plain()
    try:
        charts.check(source, body.viz.model_dump())
    except charts.TileError as exc:
        raise HTTPException(422, {"message": str(exc)}) from exc
    lake = _lake(settings)
    return _query(lambda: charts.preview(lake, source))
