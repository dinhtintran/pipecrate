"""The platform's lakehouse as a destination: Iceberg tables, queryable with Trino.

Like the platform PostgreSQL, it stores no credentials: the S3 keys and addresses come
from the settings each time, and only the schema (Iceberg namespace) is chosen.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.lakehouse import LakehouseError, Trino, dlt_destination, ensure_warehouse
from pipecrate.settings import Settings

NOT_CONFIGURED = "This platform has no lakehouse configured."


class LakehouseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_name: str = Field(default="raw", alias="schema", pattern=r"^[a-z_][a-z0-9_]{0,62}$")


class LakehouseDestination:
    id = "lakehouse"
    title = "Lakehouse"
    description = "The platform's shared storage: Iceberg tables you can query with SQL."
    fields = (
        FormField("schema", "Schema", default="raw",
                  help="Loaded tables go here. It is created on the first load if missing."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        if settings.lakehouse is None:
            raise ConfigError({"type": NOT_CONFIGURED})
        try:
            parsed = LakehouseConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, {
                "schema": "Use lowercase letters, digits and _; start with a letter or _."
            }) from exc
        return parsed.model_dump(by_alias=True), None

    def target(self, config: dict) -> str:
        return f"Lakehouse · schema {config['schema']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [settings.lakehouse.s3_secret_key] if settings.lakehouse else []

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        lake = settings.lakehouse
        if lake is None:
            raise LakehouseError(NOT_CONFIGURED)
        ensure_warehouse(lake)
        return dlt_destination(lake), config["schema"]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        lake = settings.lakehouse
        if lake is None:
            return TestResult(False, [Check("catalog", "Lakehouse catalog", False,
                                            NOT_CONFIGURED)])
        masked = [lake.s3_secret_key]
        checks: list[Check] = []
        try:
            ensure_warehouse(lake)
            checks.append(Check("catalog", "Lakehouse catalog", True,
                                f"Warehouse {lake.warehouse} is ready."))
        except LakehouseError as exc:
            checks.append(Check("catalog", "Lakehouse catalog", False, clean(str(exc), masked)))
            return TestResult(False, checks)
        try:
            Trino(lake).execute("SELECT 1")
            checks.append(Check("trino", "SQL engine (Trino)", True, "Trino answers queries."))
        except Exception as exc:  # noqa: BLE001 - any client error means "not reachable"
            checks.append(Check("trino", "SQL engine (Trino)", False,
                                clean(str(exc) or type(exc).__name__, masked)))
        return TestResult(all(c.ok for c in checks), checks)


def ensure_default(db, settings: Settings) -> bool:
    """Create the "Lakehouse" destination on first start, so it is ready to pick.
    Returns True when it was created. Does nothing if any lakehouse destination exists."""
    from sqlalchemy import select

    from pipecrate.db import Destination

    if settings.lakehouse is None:
        return False
    with db.session() as session:
        if session.scalar(select(Destination.id).where(Destination.type == "lakehouse")):
            return False
        name = "Lakehouse"
        if session.scalar(select(Destination.id).where(Destination.name == name)):
            name = "Platform lakehouse"
        session.add(Destination(name=name, type="lakehouse", config={"schema": "raw"},
                                secret=None))
    return True
