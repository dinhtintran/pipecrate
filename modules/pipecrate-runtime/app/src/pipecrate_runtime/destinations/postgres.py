"""PostgreSQL destination: any reachable server, or the platform's own database.

A "platform" destination stores no credentials: host, user and password come from the
runtime's settings each time they are needed, so rotating them in `.env` keeps working.
"""

from __future__ import annotations

from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.engine import URL

from pipecrate_runtime.connectors import Check, ConfigError, TestResult, clean, explain
from pipecrate_runtime.connectors import Field as FormField
from pipecrate_runtime.settings import Settings

CONNECT_TIMEOUT = 5
_HOST = r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$"
_IDENT = r"^[a-z_][a-z0-9_]{0,62}$"


HINTS = {
    "host": "Enter a host name or an IP address.",
    "port": "Enter a port between 1 and 65535.",
    "database": "Use letters, digits, _ $ or - (up to 63 characters).",
    "username": "Use letters, digits, _ . @ $ or - (up to 63 characters).",
    "schema": "Use lowercase letters, digits and _; start with a letter or _.",
    "sslmode": "Choose one of: disable, prefer, require, verify-ca, verify-full.",
}


class PostgresConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: bool = False
    host: str | None = Field(default=None, max_length=253, pattern=_HOST)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_$\-]{0,62}$")
    username: str | None = Field(default=None, max_length=63,
                                 pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.@$\-]{0,62}$")
    schema_name: str = Field(default="raw", alias="schema", pattern=_IDENT)
    sslmode: Literal["disable", "prefer", "require", "verify-ca", "verify-full"] = "prefer"

    @model_validator(mode="after")
    def _server_fields(self) -> PostgresConfig:
        if self.platform:
            self.host = self.username = None
            self.port = 5432
        else:
            missing = {name: "Required." for name in ("host", "username")
                       if not getattr(self, name)}
            if missing:
                raise ValueError(next(iter(missing)) + " is required")
        return self


class PostgresSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=1024)


class PostgresDestination:
    id = "postgres"
    title = "PostgreSQL"
    description = "Load into a PostgreSQL database (version 12 or newer)."
    fields = (
        FormField("host", "Host", required=True, placeholder="db.example.com"),
        FormField("port", "Port", kind="number", default=5432),
        FormField("database", "Database", required=True, placeholder="analytics"),
        FormField("username", "Username", required=True),
        FormField("password", "Password", kind="password", required=True, secret=True),
        FormField("schema", "Schema", default="raw",
                  help="Loaded tables go here. It is created on the first load if missing."),
        FormField("sslmode", "SSL mode", kind="select", default="prefer",
                  options=("disable", "prefer", "require", "verify-ca", "verify-full"),
                  help="Use require (or stricter) for servers reached over the internet."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        try:
            parsed = PostgresConfig.model_validate(config)
        except ValidationError as exc:
            errors = ConfigError.from_pydantic(exc, HINTS)
            # The model-level check reports "<field> is required"; attach it to the field.
            if "_" in errors.fields and errors.fields["_"].endswith(" is required"):
                errors.fields[errors.fields.pop("_").split()[0]] = "Required."
            raise errors from exc
        if parsed.platform:
            platform = settings.platform_db
            if platform is None:
                raise ConfigError({"platform": "This platform has no PostgreSQL to offer."})
            if parsed.database not in platform.databases:
                raise ConfigError({"database": "Choose one of: "
                                   + ", ".join(platform.databases)})
            return parsed.model_dump(by_alias=True), None

        given = {k: v for k, v in (secret or {}).items() if v not in (None, "")}
        merged = {**(stored_secret or {}), **given}
        try:
            stored = PostgresSecret.model_validate(merged).model_dump()
        except ValidationError as exc:
            raise ConfigError({"password": "Required."}) from exc
        return parsed.model_dump(by_alias=True), stored

    def target(self, config: dict) -> str:
        where = "Platform PostgreSQL" if config.get("platform") \
            else f"{config['host']}:{config['port']}"
        return f"{where} · {config['database']} · schema {config['schema']}"

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        params = _connection_params(config, secret, settings)
        password = params.get("password", "")
        checks: list[Check] = []
        try:
            with psycopg.connect(**params, connect_timeout=CONNECT_TIMEOUT, autocommit=True,
                                 application_name="pipecrate-test") as conn:
                version = conn.execute("SHOW server_version").fetchone()[0]
                checks.append(Check("connect", "Connect and sign in", True,
                                    f"Connected to PostgreSQL {version.split()[0]}."))
                checks.append(_schema_check(conn, config["schema"]))
        except psycopg.Error as exc:
            if not checks:
                checks.append(Check("connect", "Connect and sign in", False,
                                    explain(str(exc), params["host"], params["port"],
                                            [password])))
            else:
                checks.append(Check("schema", "Permission to create tables", False,
                                    clean(str(exc), [password])))
        return TestResult(all(c.ok for c in checks), checks)

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        """Values to mask in run logs."""
        return [_connection_params(config, secret, settings)["password"]]

    def dlt_target(self, config: dict, secret: dict | None,
                   settings: Settings) -> tuple[str, str]:
        """(credentials URL for dlt's postgres destination, dataset name = schema)."""
        params = _connection_params(config, secret, settings)
        url = URL.create("postgresql", username=params["user"], password=params["password"],
                         host=params["host"], port=params["port"], database=params["dbname"],
                         query={"sslmode": params["sslmode"],
                                "connect_timeout": str(CONNECT_TIMEOUT)})
        return url.render_as_string(hide_password=False), config["schema"]


def _connection_params(config: dict, secret: dict | None, settings: Settings) -> dict:
    if config.get("platform"):
        platform = settings.platform_db
        if platform is None:
            raise ConfigError({"platform": "This platform has no PostgreSQL to offer."})
        return {"host": platform.host, "port": platform.port, "user": platform.user,
                "password": platform.password, "dbname": config["database"],
                "sslmode": "disable"}
    return {"host": config["host"], "port": config["port"], "user": config["username"],
            "password": (secret or {}).get("password", ""), "dbname": config["database"],
            "sslmode": config["sslmode"]}


def _schema_check(conn: psycopg.Connection, schema: str) -> Check:
    label = "Permission to create tables"
    exists = conn.execute("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = %s)",
                          (schema,)).fetchone()[0]
    if exists:
        ok = conn.execute("SELECT has_schema_privilege(%s, 'CREATE')", (schema,)).fetchone()[0]
        return Check("schema", label, ok,
                     f"Can create tables in schema {schema}." if ok else
                     f"The user has no CREATE permission on schema {schema}.")
    ok = conn.execute("SELECT has_database_privilege(current_database(), 'CREATE')"
                      ).fetchone()[0]
    return Check("schema", label, ok,
                 f"Schema {schema} does not exist yet; it will be created on the first load."
                 if ok else f"Schema {schema} does not exist and the user cannot create it.")
