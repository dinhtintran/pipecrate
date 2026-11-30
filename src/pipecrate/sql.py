"""Running SQL from the editor against the lakehouse (Trino).

Editor queries run as the Trino user READER, which deploy/trino/rules.json makes read-only:
Trino itself refuses writes, so no statement parsing is needed for safety. Results are
capped at MAX_ROWS rows, and each query at MAX_RUNTIME.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import math
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from pipecrate.lakehouse import STAGE_PREFIX, TRINO_CATALOG, literal
from pipecrate.settings import Lakehouse

READER = "pipecrate-reader"
MAX_ROWS = 1000
MAX_RUNTIME = "5m"
MAX_CELL = 2000  # characters kept per text value
BROWSE_COLUMNS = 20000


class QueryError(Exception):
    """A problem with the query itself (shown to the user next to the editor)."""

    def __init__(self, message: str, line: int | None = None, column: int | None = None):
        super().__init__(message)
        self.message, self.line, self.column = message, line, column


class EngineUnavailable(Exception):
    """Trino could not be reached or failed internally."""


def _connect(lake: Lakehouse, schema: str | None):
    import trino

    url = urlsplit(lake.trino_url)
    return trino.dbapi.connect(
        host=url.hostname, port=url.port or (443 if url.scheme == "https" else 80),
        http_scheme=url.scheme, user=READER, catalog=TRINO_CATALOG, schema=schema,
        session_properties={"query_max_execution_time": MAX_RUNTIME},
        request_timeout=330, source="pipecrate-sql-editor")


Connect = Callable[[Lakehouse, str | None], Any]


def run_query(lake: Lakehouse, sql: str, schema: str | None = None, limit: int = MAX_ROWS,
              connect: Connect | None = None, max_rows: int = MAX_ROWS) -> dict:
    """Run one statement. Returns columns, at most `limit` rows, and whether more exist."""
    import trino.exceptions as errors

    statement = sql.strip().rstrip(";").strip()
    if not statement:
        raise QueryError("Write a query first.")
    limit = max(1, min(limit, max_rows))
    started = time.monotonic()
    cursor = None
    try:
        cursor = (connect or _connect)(lake, schema).cursor()
        cursor.execute(statement)
        rows = cursor.fetchmany(limit + 1)
        columns = [{"name": d[0], "type": str(d[1])} for d in (cursor.description or [])]
    except errors.TrinoUserError as exc:
        location = exc.error_location or (None, None)
        raise QueryError(_user_message(exc), *location) from exc
    except errors.TrinoQueryError as exc:
        raise QueryError(exc.message or str(exc)) from exc
    except (errors.HttpError, errors.TrinoConnectionError, OSError) as exc:
        raise EngineUnavailable(f"The SQL engine is not reachable: {exc}") from exc
    truncated = len(rows) > limit
    if truncated and cursor is not None:
        # The rest of the result is not needed; best effort, the query ends on its own.
        with contextlib.suppress(Exception):
            cursor.cancel()
    rows = rows[:limit]
    return {"columns": columns, "rows": [[cell(v) for v in row] for row in rows],
            "rowCount": len(rows), "truncated": truncated,
            "elapsedMs": round((time.monotonic() - started) * 1000)}


def _user_message(exc) -> str:
    text = exc.message or str(exc)
    if exc.error_name == "PERMISSION_DENIED" or "Access Denied" in text:
        return ("The SQL editor is read-only: it can query tables but not change them. "
                f"({text})")
    return text


def cell(value: Any) -> Any:
    """A JSON-safe version of a value returned by Trino."""
    if value is None or isinstance(value, bool | int | str):
        return value[:MAX_CELL] if isinstance(value, str) else value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, bytes):
        return "0x" + value[:256].hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list | tuple):
        return [cell(v) for v in value]
    if isinstance(value, dict):
        return {str(k): cell(v) for k, v in value.items()}
    return str(value)[:MAX_CELL]


def hidden(table: str) -> bool:
    """Bookkeeping tables of dlt and PipeCrate's staging tables."""
    return table.startswith("_dlt_") or table.startswith(STAGE_PREFIX)


def browse(lake: Lakehouse, connect: Connect | None = None) -> dict:
    """Schemas, tables and columns of the lakehouse, without internal tables."""
    result = run_query(
        lake, "SELECT table_schema, table_name, column_name, data_type "
              f"FROM {TRINO_CATALOG}.information_schema.columns "
              # Trino adds information_schema and a "system" schema of its own.
              f"WHERE table_schema NOT IN ({literal('information_schema')}, {literal('system')}) "
              "ORDER BY table_schema, table_name, ordinal_position",
        limit=BROWSE_COLUMNS, connect=connect, max_rows=BROWSE_COLUMNS)
    schemas: dict[str, dict[str, list]] = {}
    for schema, table, column, kind in result["rows"]:
        if hidden(table):
            continue
        schemas.setdefault(schema, {}).setdefault(table, []).append(
            {"name": column, "type": kind})
    return {"catalog": TRINO_CATALOG, "truncated": result["truncated"],
            "schemas": [{"name": s, "tables": [{"name": t, "columns": c}
                                               for t, c in tables.items()]}
                        for s, tables in schemas.items()]}
