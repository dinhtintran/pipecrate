"""Transformations: the statements built for each mode, key checks and error messages."""

from __future__ import annotations

import pytest
import trino.exceptions as errors

from pipecrate.lakehouse import LakehouseError
from pipecrate.transform import Plan, TransformError, execute, select_of

T = 'lakehouse."mart"."sales"'
STAGE = 'lakehouse."mart"."_pc_stage_sales"'


class FakeTrino:
    """Records statements; `existing` maps table -> columns, `fail` maps a statement prefix
    to an exception, `counts` answers count(*) queries."""

    def __init__(self, existing=None, fail=None, counts=None):
        self.sql: list[str] = []
        self.existing = existing or {}
        self.fail = fail or {}
        self.counts = counts or {}
        self.cancelled = False

    def execute(self, sql: str):
        flat = " ".join(sql.split())
        self.sql.append(flat)
        for prefix, exc in self.fail.items():
            if flat.startswith(prefix):
                raise exc
        for fragment, answer in self.counts.items():
            if fragment in flat:
                return [(answer,)]
        if flat.startswith(("CREATE OR REPLACE TABLE", "CREATE TABLE", "INSERT")):
            return [(5,)]
        return []

    def columns(self, schema, table):
        return [(c, "bigint") for c in self.existing.get(table, [])]

    def cancel(self):
        self.cancelled = True


def plan(mode="overwrite", sql="SELECT 1 AS id", keys=()):
    return Plan(sql=sql, schema="mart", table="sales", mode=mode, keys=list(keys))


def test_the_query_is_wrapped_so_it_cannot_escape():
    assert select_of("SELECT 1;;  \n") == "SELECT * FROM (\nSELECT 1\n)"
    # A comment on the last line cannot swallow the closing parenthesis.
    assert select_of("SELECT 1 -- last").endswith("-- last\n)")
    with pytest.raises(TransformError, match="Write a SELECT"):
        select_of("  ;  ")


def test_overwrite_replaces_the_table():
    trino = FakeTrino()
    assert execute(trino, plan("overwrite")) == 5
    assert trino.sql == ['CREATE SCHEMA IF NOT EXISTS lakehouse."mart"',
                         f"CREATE OR REPLACE TABLE {T} AS SELECT * FROM ( SELECT 1 AS id )"]


def test_append_creates_the_table_first_then_inserts():
    first = FakeTrino()
    execute(first, plan("append"))
    assert first.sql[-1].startswith(f"CREATE TABLE {T} AS SELECT * FROM (")
    later = FakeTrino(existing={"sales": ["id"]})
    execute(later, plan("append"))
    assert later.sql[-1].startswith(f"INSERT INTO {T} SELECT * FROM (")


def test_merge_stages_checks_the_key_merges_and_drops_the_stage():
    trino = FakeTrino(existing={"_pc_stage_sales": ["id", "total"], "sales": ["id"]},
                      counts={f"SELECT count(*) FROM {STAGE}": 3, "HAVING count(*) > 1": 0})
    assert execute(trino, plan("merge", keys=["id"])) == 3
    statements = trino.sql
    assert statements[1].startswith(f"CREATE OR REPLACE TABLE {STAGE} AS")
    assert statements[2].startswith(f"CREATE TABLE IF NOT EXISTS {T} AS SELECT * FROM {STAGE}")
    assert any(s == f'ALTER TABLE {T} ADD COLUMN "total" bigint' for s in statements)
    merge = next(s for s in statements if s.startswith("MERGE INTO"))
    assert 'ON t."id" = s."id"' in merge and "row_number" not in merge  # no cursor
    assert statements[-1] == f"DROP TABLE IF EXISTS {STAGE}"


def test_merge_needs_keys_that_are_columns_of_the_result():
    with pytest.raises(TransformError, match="Merge needs at least one key"):
        execute(FakeTrino(), plan("merge"))
    trino = FakeTrino(existing={"_pc_stage_sales": ["id", "total"]})
    with pytest.raises(TransformError, match="no column named 'order_id'"):
        execute(trino, plan("merge", keys=["order_id"]))
    assert trino.sql[-1] == f"DROP TABLE IF EXISTS {STAGE}"  # the stage never stays behind
    assert not any(s.startswith("MERGE") for s in trino.sql)


def test_merge_refuses_a_key_that_is_not_unique():
    trino = FakeTrino(existing={"_pc_stage_sales": ["id"]},
                      counts={f"SELECT count(*) FROM {STAGE}": 4,
                              "HAVING count(*) > 1": 2})
    with pytest.raises(TransformError, match="2 values of the key .id. appear on more than one"):
        execute(trino, plan("merge", keys=["id"]))
    assert not any(s.startswith(("MERGE", "ALTER")) for s in trino.sql)
    assert trino.sql[-1] == f"DROP TABLE IF EXISTS {STAGE}"


def test_unknown_mode():
    with pytest.raises(TransformError, match="Unknown mode"):
        execute(FakeTrino(), plan("upsert"))


def test_trino_errors_become_messages_with_the_line_in_the_users_query():
    failure = errors.TrinoUserError({
        "message": "Column 'x' cannot be resolved", "errorName": "COLUMN_NOT_FOUND",
        "errorType": "USER_ERROR", "errorLocation": {"lineNumber": 4, "columnNumber": 8}})
    trino = FakeTrino(fail={"CREATE OR REPLACE": failure})
    with pytest.raises(TransformError) as caught:
        execute(trino, plan(sql="SELECT 1\nFROM t WHERE x"))
    # Line 4 of the statement is line 2 of the user's query.
    assert str(caught.value) == "Column 'x' cannot be resolved (line 2, column 8)"
    assert trino.cancelled


def test_an_unreachable_engine_is_reported_and_cancelling_passes_through():
    down = FakeTrino(fail={"CREATE SCHEMA": ConnectionError("refused")})
    with pytest.raises(TransformError, match="not reachable"):
        execute(down, plan())
    lake = FakeTrino(fail={"CREATE OR REPLACE": LakehouseError("boom")})
    with pytest.raises(TransformError, match="boom"):
        execute(lake, plan())
    # SIGTERM arrives as a BaseException in the worker: the query is cancelled in Trino and
    # the exception is not turned into an ordinary failure.
    stopped = FakeTrino(fail={"CREATE OR REPLACE": KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        execute(stopped, plan())
    assert stopped.cancelled
