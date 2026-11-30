"""The shared lakehouse: Iceberg tables on S3 storage (SeaweedFS), a REST catalog
(Lakekeeper) and Trino, all inside the platform.

How a connection loads into it (D-022):
- Replace and append tables are written by dlt straight into Iceberg tables.
- Upsert tables are appended by dlt to a staging table `_pc_stage_<table>`; Trino then
  merges the staging rows into the target table (MERGE INTO, newest cursor value per key),
  adds columns that appeared in the source, and empties the staging table. pyiceberg's own
  upsert breaks when a source adds a column, which is why Trino merges.
- Full reload drops the tables (dlt drops its own; the merge target is dropped here) and
  loads everything again.
"""

from __future__ import annotations

import contextlib
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from pipecrate.settings import Lakehouse

TRINO_CATALOG = "lakehouse"
STAGE_PREFIX = "_pc_stage_"
TIMEOUT = 10


class LakehouseError(RuntimeError):
    pass


# -- catalog setup --------------------------------------------------------------------

def _call(method: str, url: str, body: dict | None = None) -> tuple[int, Any]:
    request = urllib.request.Request(
        url, method=method, data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "PipeCrate"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            text = response.read().decode()
            status = response.status
    except urllib.error.HTTPError as exc:
        text, status = exc.read().decode(errors="replace"), exc.code
    except OSError as exc:
        raise LakehouseError(f"Cannot reach the lakehouse catalog: {exc}") from exc
    try:
        return status, json.loads(text) if text else None
    except ValueError:
        return status, text


def ensure_warehouse(lake: Lakehouse) -> bool:
    """Bootstrap the catalog and create the warehouse when missing. Returns True when it
    created the warehouse. Safe to call on every start."""
    base = f"{lake.catalog_url}/management/v1"
    status, info = _call("GET", f"{base}/info")
    if status != 200:
        raise LakehouseError(f"Catalog answered {status} to /info")
    if not info.get("bootstrapped"):
        status, answer = _call("POST", f"{base}/bootstrap", {"accept-terms-of-use": True})
        if status not in (200, 204):
            raise LakehouseError(f"Could not bootstrap the catalog: {answer}")
    status, listed = _call("GET", f"{base}/warehouse")
    if status != 200:
        raise LakehouseError(f"Catalog answered {status} when listing warehouses")
    if any(w.get("name") == lake.warehouse for w in listed.get("warehouses", [])):
        return False
    status, answer = _call("POST", f"{base}/warehouse", {
        "warehouse-name": lake.warehouse,
        "storage-profile": {
            "type": "s3", "bucket": lake.bucket, "key-prefix": "warehouse",
            "endpoint": lake.s3_endpoint, "region": lake.s3_region,
            "path-style-access": True, "flavor": "s3-compat",
            # SeaweedFS has no STS; engines use their own keys. Remote signing caused
            # intermittent 403s in the spike, so it is off as well.
            "sts-enabled": False, "remote-signing-enabled": False},
        "storage-credential": {
            "type": "s3", "credential-type": "access-key",
            "aws-access-key-id": lake.s3_access_key,
            "aws-secret-access-key": lake.s3_secret_key}})
    if status not in (200, 201):
        raise LakehouseError(f"Could not create the warehouse: {answer}")
    return True


# -- dlt ------------------------------------------------------------------------------

def catalog_config(lake: Lakehouse) -> dict[str, str]:
    """pyiceberg REST catalog properties, including the S3 keys engines write with."""
    return {"type": "rest", "uri": f"{lake.catalog_url}/catalog",
            "warehouse": lake.warehouse, "s3.endpoint": lake.s3_endpoint,
            "s3.access-key-id": lake.s3_access_key,
            "s3.secret-access-key": lake.s3_secret_key, "s3.region": lake.s3_region,
            "s3.path-style-access": "true"}


def dlt_destination(lake: Lakehouse):
    """dlt's filesystem destination writing Iceberg tables through the catalog.

    dlt reads the catalog settings from its config, so they are set in this process's
    environment (each run is its own worker process).
    """
    import dlt

    os.environ["ICEBERG_CATALOG__ICEBERG_CATALOG_TYPE"] = "rest"
    os.environ["ICEBERG_CATALOG__ICEBERG_CATALOG_CONFIG"] = json.dumps(catalog_config(lake))
    return dlt.destinations.filesystem(
        # Under the warehouse prefix: the catalog rejects table locations outside it.
        bucket_url=f"{lake.location}/pipecrate",
        credentials={"aws_access_key_id": lake.s3_access_key,
                     "aws_secret_access_key": lake.s3_secret_key,
                     "endpoint_url": lake.s3_endpoint, "region_name": lake.s3_region})


def staging_table(table: str) -> str:
    return f"{STAGE_PREFIX}{table}"


# -- Trino ----------------------------------------------------------------------------

def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


class Trino:
    """A small Trino client for statements PipeCrate runs itself."""

    def __init__(self, lake: Lakehouse, user: str = "pipecrate",
                 session_properties: dict[str, str] | None = None):
        import trino

        url = urlsplit(lake.trino_url)
        self._connection = trino.dbapi.connect(
            host=url.hostname, port=url.port or (443 if url.scheme == "https" else 80),
            http_scheme=url.scheme, user=user, catalog=TRINO_CATALOG,
            session_properties=session_properties or {}, request_timeout=600)
        self._cursor = None

    def execute(self, sql: str) -> list[tuple]:
        self._cursor = self._connection.cursor()
        self._cursor.execute(sql)
        return [tuple(row) for row in self._cursor.fetchall()]

    def cancel(self) -> None:
        """Stop the statement being run (best effort), e.g. when a run is cancelled."""
        if self._cursor is not None:
            with contextlib.suppress(Exception):
                self._cursor.cancel()

    def columns(self, schema: str, table: str) -> list[tuple[str, str]]:
        rows = self.execute(
            f"SELECT column_name, data_type FROM {TRINO_CATALOG}.information_schema.columns "
            f"WHERE table_schema = {literal(schema)} AND table_name = {literal(table)} "
            "ORDER BY ordinal_position")
        return [(name, kind) for name, kind in rows]


@dataclass(frozen=True)
class Merge:
    table: str  # normalized destination table name
    keys: list[str]
    # Newest value wins when a key is staged more than once. Without a cursor every key
    # must be staged once (transformations: the result must have one row per key).
    cursor: str | None = None


def merge_staged(trino: Trino, schema: str, merge: Merge, full_reload: bool) -> int:
    """Merge the staging rows into the target table, then empty the staging table.
    Returns the number of staged rows merged."""
    staging, target = staging_table(merge.table), merge.table
    fq_s = f"{TRINO_CATALOG}.{quote(schema)}.{quote(staging)}"
    fq_t = f"{TRINO_CATALOG}.{quote(schema)}.{quote(target)}"
    if full_reload:
        trino.execute(f"DROP TABLE IF EXISTS {fq_t}")
    staged = trino.execute(f"SELECT count(*) FROM {fq_s}")[0][0]
    if not staged:
        return 0
    keys = ", ".join(quote(k) for k in merge.keys)
    if merge.cursor is None:
        repeated = trino.execute(f"SELECT count(*) FROM (SELECT 1 FROM {fq_s} GROUP BY {keys} "
                                 "HAVING count(*) > 1)")[0][0]
        if repeated:
            raise LakehouseError(
                f"{repeated} value{'' if repeated == 1 else 's'} of the key "
                f"({', '.join(merge.keys)}) appear on more than one row of the result. "
                "Make the key unique in the query, or choose another mode.")
    trino.execute(f"CREATE TABLE IF NOT EXISTS {fq_t} AS SELECT * FROM {fq_s} WITH NO DATA")
    have = {name for name, _ in trino.columns(schema, target)}
    columns = trino.columns(schema, staging)
    for name, kind in columns:
        if name not in have:
            trino.execute(f"ALTER TABLE {fq_t} ADD COLUMN {quote(name)} {kind}")
    names = [quote(name) for name, _ in columns]
    on = " AND ".join(f"t.{quote(k)} = s.{quote(k)}" for k in merge.keys)
    updates = ", ".join(f"{n} = s.{n}" for n in names)
    inserted, values = ", ".join(names), ", ".join(f"s.{n}" for n in names)
    newest = (f"SELECT * FROM (SELECT *, row_number() OVER (PARTITION BY {keys} "
              f"ORDER BY {quote(merge.cursor)} DESC) AS _pc_rank FROM {fq_s}) "
              "WHERE _pc_rank = 1") if merge.cursor else f"SELECT * FROM {fq_s}"
    trino.execute(f"MERGE INTO {fq_t} t USING ({newest}) s ON {on} "
                  f"WHEN MATCHED THEN UPDATE SET {updates} "
                  f"WHEN NOT MATCHED THEN INSERT ({inserted}) VALUES ({values})")
    trino.execute(f"DELETE FROM {fq_s}")
    return staged
