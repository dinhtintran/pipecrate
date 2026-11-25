"""Source types: where connections read data from."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Protocol

from sqlalchemy.engine import Engine

from pipecrate_runtime.connectors import ConfigError, Field, TestResult
from pipecrate_runtime.settings import Settings

__all__ = ["ConfigError", "SourceType", "catalog", "registry"]


class SourceType(Protocol):
    id: str
    title: str
    description: str
    fields: tuple[Field, ...]

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]: ...

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult: ...

    def target(self, config: dict) -> str: ...

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]: ...

    def discover(self, config: dict, secret: dict | None,
                 schema: str | None) -> dict[str, Any]: ...

    def engine(self, config: dict, secret: dict | None) -> Engine: ...


# Listed as "coming soon"; nothing implements them yet. Only sources a business can connect
# with its own account and credentials, with no approval from the provider (D-019).
UPCOMING = [
    {"id": "sqlserver", "title": "SQL Server", "description": "Microsoft SQL Server tables."},
    {"id": "mongodb", "title": "MongoDB", "description": "Collections as tables."},
    {"id": "ga4", "title": "Google Analytics 4",
     "description": "Reports, via a service account in your Google Cloud project."},
    {"id": "facebook-ads", "title": "Facebook Ads",
     "description": "Your own ad accounts, via a Meta app in development mode."},
    {"id": "haravan", "title": "Haravan", "description": "Orders, customers, products."},
    {"id": "kiotviet", "title": "KiotViet", "description": "Sales, products, inventory."},
    {"id": "shopify", "title": "Shopify", "description": "Orders, products, customers."},
    {"id": "google-sheets", "title": "Google Sheets", "description": "Sheets as tables."},
    {"id": "hubspot", "title": "HubSpot", "description": "Contacts, deals, companies."},
    {"id": "rest-api", "title": "REST API", "description": "Any JSON API, described in a form."},
]


def registry() -> dict[str, SourceType]:
    from pipecrate_runtime.sources.sql import MySQLSource, PostgresSource

    return {t.id: t for t in (PostgresSource(), MySQLSource())}


def catalog(settings: Settings) -> dict:
    types = [{"id": t.id, "title": t.title, "description": t.description, "available": True,
              "fields": [asdict(f) for f in t.fields]} for t in registry().values()]
    types += [{**u, "available": False, "fields": []} for u in UPCOMING]
    return {"types": types}
