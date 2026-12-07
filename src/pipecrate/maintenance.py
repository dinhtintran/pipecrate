"""Upkeep of lakehouse tables after a run writes them (D-041).

Every load adds data files and a snapshot to each Iceberg table it writes. Left alone, a
table loaded every 15 minutes gathers thousands of small files and snapshots: queries slow
down, and storage keeps every old version of the data. So when a run has written its tables,
the worker checks each of them with one small metadata query and, when needed:

- compacts small files (`optimize`) once MIN_SMALL_FILES files are under SMALL_FILE_MB;
- expires snapshots older than the retention (`expire_snapshots`), then deletes files that
  no snapshot uses any more (`remove_orphan_files`). This waits until a snapshot is a day
  past the retention, so it happens about once a day per table.

Only the tables the run itself wrote are touched, and a connection or transformation never
runs twice at once, so upkeep never races a load of the same table. Tables nobody writes
gain no files or snapshots, so they need nothing.

Upkeep failing does not fail the run: the data is already loaded. The warning is in the
run's log and the next run tries again.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from pipecrate.lakehouse import TRINO_CATALOG, Trino, quote
from pipecrate.settings import Lakehouse

log = logging.getLogger("pipecrate.maintenance")

SMALL_FILE_MB = 32
MIN_SMALL_FILES = 20
MAX_RUNTIME = "30m"


@dataclass(frozen=True)
class Needs:
    small_files: int
    old_snapshots: int  # snapshots more than a day past the retention

    @property
    def compact(self) -> bool:
        return self.small_files >= MIN_SMALL_FILES

    @property
    def expire(self) -> bool:
        return self.old_snapshots > 0


def connect(lake: Lakehouse) -> Trino:
    return Trino(lake, session_properties={"query_max_execution_time": MAX_RUNTIME})


def _name(schema: str, table: str, suffix: str = "") -> str:
    return f"{TRINO_CATALOG}.{quote(schema)}.{quote(table + suffix)}"


def check(trino: Trino, schema: str, table: str, retention_days: int) -> Needs:
    files, snapshots = _name(schema, table, "$files"), _name(schema, table, "$snapshots")
    small, old = trino.execute(
        f"SELECT (SELECT count(*) FROM {files} "
        f"WHERE file_size_in_bytes < {SMALL_FILE_MB * 1024 * 1024}), "
        f"(SELECT count(*) FROM {snapshots} "
        f"WHERE committed_at < current_timestamp - INTERVAL '{retention_days + 1}' DAY)")[0]
    return Needs(int(small), int(old))


def tidy(trino: Trino, schema: str, table: str, retention_days: int) -> list[str]:
    """Do what the table needs. Returns what was done, for the run's log."""
    needs = check(trino, schema, table, retention_days)
    target, done = _name(schema, table), []
    if needs.compact:
        trino.execute(f"ALTER TABLE {target} EXECUTE optimize("
                      f"file_size_threshold => '{SMALL_FILE_MB}MB')")
        done.append(f"compacted {needs.small_files} small files")
    if needs.expire:
        retention = f"'{retention_days}d'"
        trino.execute(f"ALTER TABLE {target} EXECUTE expire_snapshots("
                      f"retention_threshold => {retention})")
        trino.execute(f"ALTER TABLE {target} EXECUTE remove_orphan_files("
                      f"retention_threshold => {retention})")
        done.append(f"removed snapshots older than {retention_days} days")
    return done


def tidy_tables(lake: Lakehouse, schema: str, tables: Iterable[str],
                trino: Trino | None = None) -> None:
    """Upkeep for the tables a run wrote. Logs what it did; never raises an Exception (a
    cancelled run still stops: that is a BaseException)."""
    import trino.exceptions as errors

    names = sorted(set(tables))
    if not names:
        return
    client = trino or connect(lake)
    for table in names:
        try:
            done = tidy(client, schema, table, lake.retention_days)
        except errors.TrinoUserError as exc:
            if exc.error_name == "TABLE_NOT_FOUND":  # nothing was written to it yet
                continue
            log.warning("Upkeep of %s.%s failed: %s", schema, table, exc.message or exc)
        except Exception as exc:  # noqa: BLE001 - the data is loaded; upkeep can wait
            log.warning("Upkeep of %s.%s failed: %s", schema, table, exc)
        except BaseException:
            client.cancel()  # a cancelled run must not leave a rewrite running in Trino
            raise
        else:
            if done:
                log.info("Upkeep of %s.%s: %s.", schema, table, ", ".join(done))
