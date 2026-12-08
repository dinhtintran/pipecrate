"""Source types: where connections read data from."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, Protocol

from pipecrate.connectors import ConfigError, Field, TestResult
from pipecrate.settings import Settings

if TYPE_CHECKING:
    from dlt.extract import DltSource

__all__ = ["ConfigError", "SourceType", "catalog", "registry"]


class SourceReadError(ValueError):
    """A read failure whose message is safe to show without source values or credentials."""


class SourceType(Protocol):
    id: str
    title: str
    description: str
    fields: tuple[Field, ...]
    sync_modes: tuple[str, ...]

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]: ...

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult: ...

    def target(self, config: dict) -> str: ...

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]: ...

    def discover(self, config: dict, secret: dict | None,
                 schema: str | None) -> dict[str, Any]: ...

    def extract(self, config: dict, secret: dict | None, schema: str,
                tables: list[dict]) -> AbstractContextManager[DltSource]: ...


# Coming soon, in priority order. See D-019 for the requirements to enable a source.
UPCOMING = [
    {"id": "shopify", "title": "Shopify", "description": "Products from your store catalog."},
    {"id": "hubspot", "title": "HubSpot", "description": "CRM data via a scoped service key."},
    {"id": "facebook-ads", "title": "Facebook Ads",
     "description": "Campaign performance and ad reporting."},
    {"id": "haravan", "title": "Haravan", "description": "Orders, customers, products."},
    {"id": "kiotviet", "title": "KiotViet", "description": "Sales, products, inventory."},
]


GOOGLE = ("google-sheets", "ga4")


def registry() -> dict[str, SourceType]:
    from pipecrate.sources.cloud_storage import registry as cloud_storage_sources
    from pipecrate.sources.csv import CsvSource
    from pipecrate.sources.excel import ExcelSource
    from pipecrate.sources.ga4 import Ga4Source
    from pipecrate.sources.mongodb import MongoSource
    from pipecrate.sources.restapi import RestApiSource
    from pipecrate.sources.sheets import SheetsSource
    from pipecrate.sources.sql import MySQLSource, PostgresSource, SqlServerSource

    return {t.id: t for t in (PostgresSource(), MySQLSource(), SqlServerSource(),
                              MongoSource(), RestApiSource(), CsvSource(), ExcelSource(),
                              SheetsSource(), Ga4Source(), *cloud_storage_sources())}


def catalog(settings: Settings) -> dict:
    types = []
    for source in registry().values():
        # Google sources are previews until verified with a real account (D-019).
        available = source.id not in GOOGLE or settings.google_sheets_enabled
        types.append({"id": source.id, "title": source.title, "description": source.description,
                      "available": available,
                      "namePlaceholder": getattr(source, "name_placeholder", None),
                      "fields": [asdict(f) for f in source.fields] if available else []})
    types += [{**u, "available": False, "fields": []} for u in UPCOMING]
    return {"types": types}
