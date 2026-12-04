"""Execute one run: `python -m pipecrate.worker RUN_ID`.

Started by the runner in its own process, so a run can use lots of memory or crash without
taking the web app down. Output (stdout/stderr) is the run's log. The worker records the
outcome itself; the runner only steps in if the process dies without doing so.

A run is either a connection run or a transformation run (transform.py), which writes the
result of a SELECT to a lakehouse table through Trino.

Each connection is its own dlt pipeline (`pipecrate_connection_<id>`) with its own schema
in the destination dataset, so connections sharing a schema never touch each other's
tables. dlt keeps incremental cursors in the destination, so no local state is needed.

After a run writes lakehouse tables, it compacts and expires them (maintenance.py).

Cancelling: the API marks the run cancelled, then the runner sends SIGTERM. The worker turns
it into the `Cancelled` exception so temporary files and connections are cleaned up, and
never overwrites the cancelled status.
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import tempfile
import time
import traceback

# Self-hosted: never send usage telemetry. Must be set before dlt is imported.
os.environ.setdefault("RUNTIME__DLTHUB_TELEMETRY", "false")

from sqlalchemy import update  # noqa: E402

from pipecrate import charts, transform  # noqa: E402
from pipecrate.connectors import clean  # noqa: E402
from pipecrate.db import (  # noqa: E402
    Connection,
    Database,
    Destination,
    Run,
    Source,
    Transformation,
    utcnow,
)
from pipecrate.destinations import registry as destination_types  # noqa: E402
from pipecrate.security import Vault  # noqa: E402
from pipecrate.settings import Settings  # noqa: E402
from pipecrate.sources import registry as source_types  # noqa: E402

log = logging.getLogger("pipecrate.worker")


class Cancelled(BaseException):  # noqa: N818 - not an error; BaseException skips `except Exception`
    """Raised in the worker when the runner asks it to stop."""


def _on_sigterm(signum, frame):
    raise Cancelled()


def pipeline_name(connection_id: int) -> str:
    return f"pipecrate_connection_{connection_id}"


def execute(run_id: int, settings: Settings, db: Database) -> str:
    """Run it and record the outcome. Returns the final status."""
    vault = Vault(settings.secret_key)
    plan = tplan = None
    with db.session() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise SystemExit(f"run {run_id} not found")
        if run.status not in ("queued", "running"):
            log.info("Run #%s is %s; nothing to do.", run_id, run.status)
            return run.status
        if run.started_at is None:
            run.started_at = utcnow()
        run.status = "running"
        if run.transformation_id is not None:
            transformation = session.get(Transformation, run.transformation_id)
            tplan = (transformation.name,
                     transform.Plan(sql=transformation.sql, schema=transformation.target_schema,
                                    table=transformation.target_table,
                                    mode=transformation.mode, keys=list(transformation.keys)))
        else:
            connection = session.get(Connection, run.connection_id)
            source = session.get(Source, connection.source_id)
            destination = session.get(Destination, connection.destination_id)
            plan = {
                "connection": connection.id, "name": connection.name,
                "config": dict(connection.config), "full_reload": run.full_reload,
                "source": (source.type, dict(source.config),
                           vault.decrypt(source.secret) if source.secret else None,
                           source.name),
                "destination": (destination.type, dict(destination.config),
                                vault.decrypt(destination.secret) if destination.secret
                                else None, destination.name),
            }

    if tplan is not None:
        return _execute_transformation(run_id, *tplan, settings, db)

    src_type = source_types()[plan["source"][0]]
    dst_type = destination_types()[plan["destination"][0]]
    secrets = (src_type.secrets(plan["source"][1], plan["source"][2], settings)
               + dst_type.secrets(plan["destination"][1], plan["destination"][2], settings))
    try:
        counts = _load(plan, src_type, dst_type, settings)
    except Cancelled:
        log.warning("Run cancelled; stopped before it finished. Tables already loaded in this "
                    "run keep their new rows; the next run continues from there.")
        return "cancelled"
    except Exception as exc:  # noqa: BLE001 - any failure is reported on the run
        detail = clean(_root_message(exc), secrets)
        log.error("Run failed: %s", detail)
        log.debug("".join(traceback.format_exception(exc)))
        _finish(db, run_id, "failed", error=detail)
        return "failed"
    total = sum(counts.values())
    log.info("Loaded %d row%s: %s", total, "" if total == 1 else "s",
             ", ".join(f"{t}={n}" for t, n in sorted(counts.items())) or "no changes")
    _finish(db, run_id, "succeeded", rows=total, tables=counts)
    return "succeeded"


def _execute_transformation(run_id: int, name: str, plan: transform.Plan, settings: Settings,
                            db: Database) -> str:
    """Run a transformation and record the outcome. Returns the final status."""
    target = f"{plan.schema}.{plan.table}"
    log.info("Transformation %r: %s -> %s", name, plan.mode, target)
    try:
        if settings.lakehouse is None:
            raise transform.TransformError("This platform has no lakehouse configured.")
        from pipecrate.lakehouse import ensure_warehouse

        ensure_warehouse(settings.lakehouse)
        rows = transform.execute(transform.connect(settings.lakehouse), plan)
    except Cancelled:
        log.warning("Run cancelled; the query was stopped. A table that was being replaced "
                    "keeps its previous content.")
        return "cancelled"
    except transform.TransformError as exc:
        log.error("Run failed: %s", exc)
        _finish(db, run_id, "failed", error=str(exc))
        return "failed"
    except Exception as exc:  # noqa: BLE001 - any failure is reported on the run
        detail = _root_message(exc)
        log.error("Run failed: %s", detail)
        log.debug("".join(traceback.format_exception(exc)))
        _finish(db, run_id, "failed", error=detail)
        return "failed"
    try:
        from pipecrate.maintenance import tidy_tables

        tidy_tables(settings.lakehouse, plan.schema, [plan.table])
    except Cancelled:
        log.warning("Run cancelled during table upkeep; the new data was already written.")
        return "cancelled"
    _finish(db, run_id, "succeeded", rows=rows, tables={target: rows})
    return "succeeded"


def _load(plan: dict, src_type, dst_type, settings: Settings) -> dict[str, int]:
    import dlt

    config = plan["config"]
    tables = config["tables"]
    supported_modes = getattr(dst_type, "sync_modes", None)
    if supported_modes and any(t["mode"] not in supported_modes for t in tables):
        raise RuntimeError(f"{dst_type.title} supports Replace and Append.")
    prefix = config.get("tablePrefix", "")
    _, src_config, src_secret, src_name = plan["source"]
    dst_kind, dst_config, dst_secret, dst_name = plan["destination"]
    lake = settings.lakehouse if dst_kind == "lakehouse" else None
    if dst_kind == "lakehouse" and lake is None:
        raise RuntimeError("This platform has no lakehouse configured.")
    log.info("Connection %r: %s -> %s, %d table%s%s", plan["name"], src_name, dst_name,
             len(tables), "" if len(tables) == 1 else "s",
             " (full reload: tables are dropped and loaded again)" if plan["full_reload"]
             else "")

    name = pipeline_name(plan["connection"])
    with src_type.extract(src_config, src_secret, config["schema"], tables) as source:
        for table in tables:
            hints = _hints(table, prefix, lake is not None, getattr(src_type, "cursor_lag", None))
            source.resources[table["name"]].apply_hints(**hints)
            log.info("  %s -> %s (%s%s)", table["name"], prefix + table["name"], table["mode"],
                     f", cursor {table['cursor']}" if table.get("cursor") else "")

        destination, dataset = dst_type.dlt_target(dst_config, dst_secret, settings)
        with tempfile.TemporaryDirectory(prefix="pipecrate-dlt-") as workdir:
            pipeline = dlt.pipeline(pipeline_name=name, destination=destination,
                                    dataset_name=dataset, pipelines_dir=workdir)
            info = pipeline.run(source, schema=dlt.Schema(name),
                                refresh="drop_sources" if plan["full_reload"] else None,
                                loader_file_format=getattr(dst_type, "loader_file_format", None),
                                table_format=getattr(dst_type, "table_format", None))
            if info.has_failed_jobs:
                raise RuntimeError("some tables failed to load; see the log above")
            counts = dict(pipeline.last_trace.last_normalize_info.row_counts)
            if lake is not None:
                counts = _merge_into_lakehouse(lake, pipeline.default_schema, dataset, tables,
                                               prefix, counts, plan["full_reload"])
                _upkeep(lake, dataset, pipeline.default_schema.naming, tables, prefix)
    loaded = {f"{prefix}{t['name']}": 0 for t in tables}  # unchanged tables show 0
    loaded.update({t: n for t, n in counts.items() if not t.startswith("_dlt")})
    return loaded


def _hints(table: dict, prefix: str, lakehouse: bool, lag: float | None = None) -> dict:
    import dlt

    target = f"{prefix}{table['name']}"
    if table["mode"] == "full":
        hints: dict = {"table_name": target, "write_disposition": "replace"}
    elif table["mode"] == "merge" and lakehouse:
        # Staged by dlt, merged by Trino (see lakehouse.py).
        from pipecrate.lakehouse import staging_table

        hints = {"table_name": staging_table(target), "write_disposition": "append"}
    else:
        hints = {"table_name": target, "write_disposition": table["mode"]}  # append | merge
    if table["mode"] != "full" and table.get("cursor"):
        # Spreadsheet-like sources merge by key without a cursor: they are read whole.
        # `lag` (in days for date cursors): sources whose recent data keeps changing, such
        # as GA4, read those days again and Upsert replaces them.
        hints["incremental"] = dlt.sources.incremental(table["cursor"], lag=lag)
    if lakehouse:
        hints["table_format"] = "iceberg"
    return hints


def _merge_into_lakehouse(lake, schema, dataset: str, tables: list[dict], prefix: str,
                          counts: dict[str, int], full_reload: bool) -> dict[str, int]:
    """Run Trino merges for upsert tables; report their rows under the target's name."""
    from pipecrate.lakehouse import Merge, Trino, merge_staged, staging_table

    naming = schema.naming
    merges = [t for t in tables if t["mode"] == "merge"]
    if not merges:
        return counts
    trino = Trino(lake)
    for table in merges:
        target = naming.normalize_table_identifier(f"{prefix}{table['name']}")
        staging = naming.normalize_table_identifier(staging_table(f"{prefix}{table['name']}"))
        columns = schema.get_table(staging)["columns"] if staging in schema.tables else {}
        keys = [c for c, spec in columns.items() if spec.get("primary_key")]
        if not keys:
            raise RuntimeError(f"table {table['name']}: Upsert needs a primary key in the "
                               "source; choose Append or Replace instead")
        cursor = naming.normalize_identifier(table["cursor"]) if table.get("cursor") else None
        # Without a cursor (merge by key) every key must appear once in the source.
        merged = merge_staged(trino, dataset, Merge(target, keys, cursor), full_reload)
        log.info("  merged %d row%s into %s", merged, "" if merged == 1 else "s", target)
        counts.pop(staging, None)
        counts[target] = merged
    return counts


def _upkeep(lake, dataset: str, naming, tables: list[dict], prefix: str) -> None:
    """Compact and expire the lakehouse tables this run wrote (maintenance.py)."""
    from pipecrate.lakehouse import staging_table
    from pipecrate.maintenance import tidy_tables

    written = []
    for table in tables:
        name = f"{prefix}{table['name']}"
        written.append(naming.normalize_table_identifier(name))
        if table["mode"] == "merge":  # emptied after every merge: it gains snapshots too
            written.append(naming.normalize_table_identifier(staging_table(name)))
    tidy_tables(lake, dataset, written)


def _root_message(exc: BaseException) -> str:
    """dlt wraps driver errors several levels deep; the innermost message is the useful one."""
    seen = exc
    while seen.__cause__ is not None or (seen.__context__ is not None
                                         and not seen.__suppress_context__):
        seen = seen.__cause__ or seen.__context__
    inner = str(seen) or type(seen).__name__
    outer = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    return inner if inner in outer or len(outer) > 300 else f"{outer} ({inner})"


def _finish(db: Database, run_id: int, status: str, rows: int | None = None,
            tables: dict | None = None, error: str | None = None) -> None:
    # Only a run still marked running is updated: a cancelled run stays cancelled.
    with db.session() as session:
        changed = session.execute(update(Run).where(Run.id == run_id, Run.status == "running")
                                  .values(status=status, finished_at=utcnow(), rows_loaded=rows,
                                          tables=tables, error=error)).rowcount
    if status == "succeeded" and changed:
        # New data: dashboards read again. Done here, as the run turns succeeded, so nobody
        # sees a finished run next to numbers from before it.
        charts.invalidate(db)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not args[0].isdigit():
        print("usage: python -m pipecrate.worker RUN_ID", file=sys.stderr)
        return 2
    logging.basicConfig(level=os.environ.get("RUNTIME_LOG_LEVEL", "INFO"), stream=sys.stdout,
                        format="%(asctime)s UTC %(levelname)s %(message)s", force=True)
    logging.Formatter.converter = time.gmtime  # say which clock the log uses
    signal.signal(signal.SIGTERM, _on_sigterm)
    settings = Settings.from_env()
    status = execute(int(args[0]), settings, Database(settings.database_url))
    return 0 if status == "succeeded" else 1


if __name__ == "__main__":
    sys.exit(main())
