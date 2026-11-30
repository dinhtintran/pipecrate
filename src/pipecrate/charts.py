"""Dashboard tiles: turn a tile's source into SQL, run it read-only, and cache the result.

A tile reads either a table, described by a form (the x column, an optional date bucket,
an optional series column, and measures such as sum of a column), or a SQL query that
someone wrote. Both run like the SQL editor: as the read-only Trino user (D-023), so a tile
can never change data. Results are cached per tile; the cache is dropped when the tile's
query changes, after TTL, and whenever a connection or transformation run succeeds,
because new data may have arrived (D-026).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import delete

from pipecrate import sql as engine
from pipecrate.db import Database, TileResult, utcnow
from pipecrate.lakehouse import quote
from pipecrate.settings import Lakehouse

VIZ_TYPES = ("bar", "line", "area", "pie", "table", "kpi", "text")
CHARTS = ("bar", "line", "area", "pie")
AGGREGATES = {"sum": "sum({c})", "avg": "avg({c})", "min": "min({c})", "max": "max({c})",
              "count": "count(*)", "count_distinct": "count(DISTINCT {c})"}
BUCKETS = ("day", "week", "month", "quarter", "year")
MAX_ROWS = 5000
TTL = timedelta(minutes=15)
Run = Callable[..., dict]


class TileError(ValueError):
    """The tile's settings cannot make a query; the message names what to fix."""


def measure_name(measure: dict) -> str:
    """The result column of a measure: count, sum_revenue, count_distinct_customer_id."""
    agg = measure["agg"]
    return "count" if agg == "count" else f"{agg}_{measure['column']}"


def check(source: dict | None, viz: dict) -> None:
    """Raise TileError when the source cannot feed this kind of tile."""
    kind = viz.get("type")
    if kind not in VIZ_TYPES:
        raise TileError(f"Unknown tile type {kind!r}.")
    if kind == "text":
        if source is not None:
            raise TileError("A text tile has no data source.")
        return
    if source is None:
        raise TileError("Choose a table or write a query.")
    if source.get("mode") == "sql":
        if not (source.get("sql") or "").strip():
            raise TileError("Write a query.")
        return
    if not source.get("schema") or not source.get("table"):
        raise TileError("Choose a table.")
    measures = source.get("measures") or []
    for m in measures:
        if m.get("agg") not in AGGREGATES:
            raise TileError(f"Unknown calculation {m.get('agg')!r}.")
        if m["agg"] != "count" and not m.get("column"):
            raise TileError("Choose the column to calculate.")
    if kind == "kpi" and len(measures) != 1:
        raise TileError("A number tile shows exactly one calculation.")
    if kind in CHARTS:
        if not source.get("x"):
            raise TileError("Choose the column for the horizontal axis (or the slices).")
        if not measures:
            raise TileError("Choose at least one value to show.")
    if kind == "pie" and (len(measures) != 1 or source.get("series")):
        raise TileError("A pie chart shows one value, without a series.")
    if source.get("bucket") and source["bucket"] not in BUCKETS:
        raise TileError(f"Unknown date grouping {source['bucket']!r}.")


def compile_source(source: dict) -> str:
    """The SQL of a source. Table sources only ever name quoted identifiers."""
    if source.get("mode") == "sql":
        return source["sql"].strip().rstrip(";").strip()
    table = f"{quote(source['schema'])}.{quote(source['table'])}"
    limit = max(1, min(int(source.get("limit") or 1000), MAX_ROWS))
    measures = source.get("measures") or []
    if not measures:
        columns = ", ".join(quote(c) for c in source.get("columns") or []) or "*"
        return f"SELECT {columns} FROM {table} LIMIT {limit}"
    select: list[str] = []
    x, bucket, series = source.get("x"), source.get("bucket"), source.get("series")
    # Only these two values are written into the SQL as they are; refuse anything else.
    if bucket and bucket not in BUCKETS:
        raise TileError(f"Unknown date grouping {bucket!r}.")
    if any(m.get("agg") not in AGGREGATES for m in measures):
        raise TileError("Unknown calculation.")
    if x:
        expr = f"date_trunc('{bucket}', {quote(x)})" if bucket else quote(x)
        select.append(f"{expr} AS {quote(x)}")
    if series:
        select.append(quote(series))
    for m in measures:
        expr = AGGREGATES[m["agg"]].format(c=quote(m.get("column") or ""))
        select.append(f"{expr} AS {quote(measure_name(m))}")
    statement = f"SELECT {', '.join(select)} FROM {table}"
    groups = int(bool(x)) + int(bool(series))
    if groups:
        statement += " GROUP BY " + ", ".join(str(i) for i in range(1, groups + 1))
        # Order by every grouping column, so rows come back in the same order each time.
        statement += f" ORDER BY {groups + 1} DESC" if source.get("sort") == "value_desc" \
            else " ORDER BY " + ", ".join(str(i) for i in range(1, groups + 1))
    return f"{statement} LIMIT {limit}"


def preview(lake: Lakehouse, source: dict, run: Run | None = None) -> dict:
    """Run a source without caching (the tile editor)."""
    sql = compile_source(source)
    run = run or engine.run_query
    return {**run(lake, sql, None, MAX_ROWS, max_rows=MAX_ROWS), "sql": sql}


def data(db: Database, lake: Lakehouse, tile_id: int, source: dict, refresh: bool = False,
         run: Run | None = None) -> dict:
    """The tile's result, from the cache when it is fresh."""
    sql = compile_source(source)
    run = run or engine.run_query
    digest = hashlib.sha256(sql.encode()).hexdigest()
    now = utcnow()
    if not refresh:
        with db.session() as session:
            cached = session.get(TileResult, tile_id)
            if cached and cached.query_hash == digest and now - cached.computed_at < TTL:
                return {**cached.result, "sql": sql, "cachedAt": cached.computed_at.isoformat()}
    result = run(lake, sql, None, MAX_ROWS, max_rows=MAX_ROWS)
    with db.session() as session:
        row = session.get(TileResult, tile_id)
        if row is None:
            session.add(TileResult(tile_id=tile_id, query_hash=digest, result=result,
                                   computed_at=now))
        else:
            row.query_hash, row.result, row.computed_at = digest, result, now
    return {**result, "sql": sql, "cachedAt": now.isoformat()}


def invalidate(db: Database) -> None:
    """New data arrived somewhere: every tile reads again next time it is shown."""
    with db.session() as session:
        session.execute(delete(TileResult))
