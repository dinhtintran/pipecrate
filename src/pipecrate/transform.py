"""Transformations: run a SELECT on the lakehouse and write its result to a table (D-025).

The user's query is always wrapped as `SELECT * FROM (<query>)` inside a statement that PipeCrate
builds, so it can only ever be a read: it cannot add statements or change another table.
Statements run as the Trino user `pipecrate` (full access), with a longer time limit than the
SQL editor.

Modes:
- overwrite: `CREATE OR REPLACE TABLE ... AS`, atomic in Iceberg: readers see the old table
  until the new one is complete.
- append: `INSERT INTO` (the table is created on the first run).
- merge: the result is staged in `_pc_stage_<table>`, then merged by the key columns
  (lakehouse.merge_staged). The result must have one row per key.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from pipecrate.lakehouse import (
    TRINO_CATALOG,
    LakehouseError,
    Merge,
    Trino,
    merge_staged,
    quote,
    staging_table,
)
from pipecrate.settings import Lakehouse

log = logging.getLogger("pipecrate.transform")

MODES = ("overwrite", "append", "merge")
MAX_RUNTIME = "1h"
IDENTIFIER = r"^[a-z][a-z0-9_]{0,62}$"  # schema and table names; Trino lower-cases names
# Every statement has two lines before the user's query ("CREATE ... AS" or "INSERT INTO ...",
# then "SELECT * FROM ("), so the query begins on line 3.
PREFIX_LINES = 2


class TransformError(Exception):
    """The transformation cannot run or failed; the message is shown to the user."""


@dataclass(frozen=True)
class Plan:
    sql: str
    schema: str
    table: str
    mode: str
    keys: list[str] = field(default_factory=list)


def connect(lake: Lakehouse) -> Trino:
    return Trino(lake, session_properties={"query_max_execution_time": MAX_RUNTIME})


def select_of(sql: str) -> str:
    """The user's query as a subquery. The closing parenthesis gets its own line so that a
    `-- comment` on the last line cannot swallow it."""
    text = sql.strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise TransformError("Write a SELECT query first.")
    return f"SELECT * FROM (\n{text}\n)"


def execute(trino: Trino, plan: Plan) -> int:
    """Run the transformation. Returns the number of rows written (merge: rows merged)."""
    if plan.mode not in MODES:
        raise TransformError(f"Unknown mode {plan.mode!r}.")
    if plan.mode == "merge" and not plan.keys:
        raise TransformError("Merge needs at least one key column.")
    select = select_of(plan.sql)
    schema = f"{TRINO_CATALOG}.{quote(plan.schema)}"
    target = f"{schema}.{quote(plan.table)}"
    try:
        trino.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        exists = bool(trino.columns(plan.schema, plan.table))
        if plan.mode == "overwrite":
            rows = _written(trino.execute(f"CREATE OR REPLACE TABLE {target} AS\n{select}"))
        elif plan.mode == "append":
            statement = f"INSERT INTO {target}\n{select}" if exists \
                else f"CREATE TABLE {target} AS\n{select}"
            rows = _written(trino.execute(statement))
        else:
            rows = _merge(trino, plan, select, target, schema)
    except BaseException:
        trino.cancel()  # a cancelled run must not leave its query running in Trino
        raise_user_error()
        raise
    log.info("Wrote %d row%s to %s.%s (%s).", rows, "" if rows == 1 else "s", plan.schema,
             plan.table, plan.mode)
    return rows


def _merge(trino: Trino, plan: Plan, select: str, target: str, schema: str) -> int:
    stage = f"{schema}.{quote(staging_table(plan.table))}"
    try:
        trino.execute(f"CREATE OR REPLACE TABLE {stage} AS\n{select}")
        columns = {name for name, _ in trino.columns(plan.schema, staging_table(plan.table))}
        missing = [k for k in plan.keys if k not in columns]
        if missing:
            raise TransformError(
                f"The query has no column named {', '.join(repr(k) for k in missing)}, "
                f"which is set as the key. Columns: {', '.join(sorted(columns))}.")
        trino.execute(f"CREATE TABLE IF NOT EXISTS {target} AS SELECT * FROM {stage} "
                      "WITH NO DATA")
        return merge_staged(trino, plan.schema, Merge(plan.table, plan.keys), False)
    finally:
        _drop(trino, stage)


def _drop(trino: Trino, table: str) -> None:
    try:
        trino.execute(f"DROP TABLE IF EXISTS {table}")
    except Exception:  # noqa: BLE001 - cleaning up must not hide the real outcome
        log.warning("Could not drop the staging table %s", table, exc_info=True)


def _written(result: list[tuple]) -> int:
    """Trino answers CREATE TABLE AS and INSERT with one row: the rows written."""
    return int(result[0][0]) if result and result[0] else 0


def raise_user_error() -> None:
    """Turn the exception being handled into a TransformError the user can read.
    Exceptions that are not about the query (cancelling, our own errors) pass through."""
    import sys

    import trino.exceptions as errors

    exc = sys.exc_info()[1]
    if isinstance(exc, TransformError):
        return
    if isinstance(exc, LakehouseError):
        raise TransformError(str(exc)) from exc
    if isinstance(exc, errors.TrinoUserError):
        raise TransformError(_located(exc)) from exc
    if isinstance(exc, errors.TrinoQueryError):
        raise TransformError(exc.message or str(exc)) from exc
    if isinstance(exc, errors.HttpError | errors.TrinoConnectionError | OSError):
        raise TransformError(f"The SQL engine is not reachable: {exc}") from exc


def _located(exc) -> str:
    """Trino's message with the position inside the user's query, not the whole statement."""
    text = exc.message or str(exc)
    line, column = exc.error_location or (None, None)
    if line and line > PREFIX_LINES:
        return f"{text} (line {line - PREFIX_LINES}, column {column})"
    return text
