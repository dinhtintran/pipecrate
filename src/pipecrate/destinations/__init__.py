"""Destination types: where connections load data."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Protocol

from pipecrate.connectors import Check, ConfigError, Field, TestResult
from pipecrate.settings import Settings

if TYPE_CHECKING:
    from dlt.common.destination import Destination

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

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]: ...

    def dlt_target(self, config: dict, secret: dict | None,
                   settings: Settings) -> tuple[Destination, str]: ...


# Shown in the catalog as "coming soon"; there is no implementation behind them yet.
UPCOMING = [
]


def registry() -> dict[str, DestinationType]:
    from pipecrate.destinations.azure import AdlsDestination, FabricDestination
    from pipecrate.destinations.bigquery import BigQueryDestination
    from pipecrate.destinations.clickhouse import ClickHouseDestination
    from pipecrate.destinations.gcs import GcsDestination
    from pipecrate.destinations.lakehouse import LakehouseDestination
    from pipecrate.destinations.mysql import MySQLDestination
    from pipecrate.destinations.postgres import PostgresDestination
    from pipecrate.destinations.s3 import S3Destination
    from pipecrate.destinations.sqlserver import SqlServerDestination

    return {t.id: t for t in (LakehouseDestination(), PostgresDestination(),
                              BigQueryDestination(), ClickHouseDestination(),
                              MySQLDestination(), SqlServerDestination(), FabricDestination(),
                              S3Destination(), GcsDestination(), AdlsDestination())}


def catalog(settings: Settings) -> dict:
    # The lakehouse is offered only when the platform runs one.
    types = [{"id": t.id, "title": t.title, "description": t.description,
              "available": t.id != "lakehouse" or settings.lakehouse is not None,
              "fields": [asdict(f) for f in t.fields]} for t in registry().values()]
    types += [{**u, "available": False, "fields": []} for u in UPCOMING]
    platform = settings.platform_db
    return {"types": types,
            "platform": {"databases": list(platform.databases)} if platform else None}
