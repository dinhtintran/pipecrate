"""Destination types: where connections load data."""

from __future__ import annotations

from dataclasses import asdict
from typing import Protocol

from pipecrate.connectors import Check, ConfigError, Field, TestResult
from pipecrate.settings import Settings

__all__ = ["Check", "ConfigError", "DestinationType", "Field", "TestResult", "catalog",
           "registry"]


class DestinationType(Protocol):
    id: str
    title: str
    description: str
    fields: tuple[Field, ...]

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        """Validate input. Returns (config, secret to store). Raises ConfigError."""

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult: ...

    def target(self, config: dict) -> str: ...


# Shown in the catalog as "coming soon"; there is no implementation behind them yet.
UPCOMING = [
    {"id": "bigquery", "title": "Google BigQuery", "description": "Serverless warehouse on GCP."},
    {"id": "clickhouse", "title": "ClickHouse", "description": "Fast columnar analytics."},
    {"id": "sqlserver", "title": "SQL Server", "description": "Microsoft SQL Server / Azure SQL."},
    {"id": "s3", "title": "Amazon S3", "description": "Parquet files in a bucket."},
]


def registry() -> dict[str, DestinationType]:
    from pipecrate.destinations.lakehouse import LakehouseDestination
    from pipecrate.destinations.postgres import PostgresDestination

    return {t.id: t for t in (LakehouseDestination(), PostgresDestination())}


def catalog(settings: Settings) -> dict:
    # The lakehouse is offered only when the platform runs one.
    types = [{"id": t.id, "title": t.title, "description": t.description,
              "available": t.id != "lakehouse" or settings.lakehouse is not None,
              "fields": [asdict(f) for f in t.fields]} for t in registry().values()]
    types += [{**u, "available": False, "fields": []} for u in UPCOMING]
    platform = settings.platform_db
    return {"types": types,
            "platform": {"databases": list(platform.databases)} if platform else None}
