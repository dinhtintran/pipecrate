"""SQL database sources (PostgreSQL, MySQL/MariaDB, SQL Server), read through SQLAlchemy.

The same engine settings serve the connection test, table discovery and dlt extraction,
so whatever passes the test is exactly what a run will use.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from pipecrate.connectors import Check, ConfigError, TestResult, clean, explain
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

CONNECT_TIMEOUT = 5
MAX_TABLES = 1000
_HOST = r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$"
# Column names that usually track "last changed", best first.
CURSOR_NAMES = ("updated_at", "modified_at", "last_modified", "last_updated", "updated",
                "modified", "update_time", "updated_on", "changed_at", "created_at")
TIME_TYPES = ("TIMESTAMP", "DATETIME", "DATE")
HINTS = {
    "host": "Enter a host name or an IP address.",
    "port": "Enter a port between 1 and 65535.",
    "database": "Use letters, digits, _ $ or - (up to 64 characters).",
    "username": "Use letters, digits, _ . @ $ or - (up to 63 characters).",
}


class SqlConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(max_length=253, pattern=_HOST)
    port: int = Field(ge=1, le=65535)
    database: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_$\-]{0,63}$")
    username: str = Field(max_length=63, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.@$\-]{0,62}$")
    sslmode: str


class SqlSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=1024)


class SqlSource:
    id: str
    title: str
    description: str
    default_port: int
    ssl_modes: tuple[str, ...]
    system_schemas: tuple[str, ...] = ()
    sync_modes = ("full", "append", "merge")

    @property
    def fields(self) -> tuple[FormField, ...]:
        return (
            FormField("host", "Host", required=True, placeholder="db.example.com"),
            FormField("port", "Port", kind="number", default=self.default_port),
            FormField("database", "Database", required=True, placeholder="shop"),
            FormField("username", "Username", required=True,
                      help="A read-only user is enough. PipeCrate never writes to sources."),
            FormField("password", "Password", kind="password", required=True, secret=True),
            FormField("sslmode", "SSL mode", kind="select", default=self.ssl_modes[1],
                      options=self.ssl_modes,
                      help="Use require (or stricter) for servers reached over the internet."),
        )

    # -- validation -------------------------------------------------------------------

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        data = {"port": self.default_port, "sslmode": self.ssl_modes[1], **config}
        try:
            parsed = SqlConfig.model_validate(data)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, HINTS) from exc
        if parsed.sslmode not in self.ssl_modes:
            raise ConfigError({"sslmode": "Choose one of: " + ", ".join(self.ssl_modes)})
        given = {k: v for k, v in (secret or {}).items() if v not in (None, "")}
        try:
            stored = SqlSecret.model_validate({**(stored_secret or {}), **given}).model_dump()
        except ValidationError as exc:
            raise ConfigError({"password": "Required."}) from exc
        return parsed.model_dump(), stored

    def target(self, config: dict) -> str:
        return f"{config['host']}:{config['port']} · {config['database']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("password", "")]

    # -- connections ------------------------------------------------------------------

    def url(self, config: dict, secret: dict | None) -> URL:
        raise NotImplementedError

    def connect_args(self, config: dict) -> dict[str, Any]:
        raise NotImplementedError

    def engine(self, config: dict, secret: dict | None) -> Engine:
        return create_engine(self.url(config, secret), poolclass=NullPool,
                             connect_args=self.connect_args(config))

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        from dlt.sources.sql_database import sql_database

        engine = self.engine(config, secret)
        try:
            yield sql_database(credentials=engine, schema=schema,
                               table_names=[table["name"] for table in tables])
        finally:
            engine.dispose()

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        password = (secret or {}).get("password", "")
        engine = self.engine(config, secret)
        checks: list[Check] = []
        try:
            with engine.connect() as conn:
                version = conn.execute(text(self.version_sql)).scalar()
                checks.append(Check("connect", "Connect and sign in", True,
                                    f"Connected to {self.title} {str(version).split()[0]}."))
                count = len(self._tables(inspect(conn), self._default_schema(config)))
                checks.append(Check("read", "Tables visible to this user", count > 0,
                                    f"Can see {count} table{'s' if count != 1 else ''} in "
                                    f"{self._default_schema(config)}." if count else
                                    f"No tables visible in {self._default_schema(config)}. "
                                    "Check the database name and the user's permissions."))
        except SQLAlchemyError as exc:
            message = str(getattr(exc, "orig", exc))
            if not checks:
                checks.append(Check("connect", "Connect and sign in", False,
                                    explain(message, config["host"], config["port"],
                                            [password])))
            else:
                checks.append(Check("read", "Tables visible to this user", False,
                                    clean(message, [password])))
        finally:
            engine.dispose()
        return TestResult(all(c.ok for c in checks), checks)

    # -- discovery --------------------------------------------------------------------

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict[str, Any]:
        """Schemas, and the tables of one schema with columns and suggested sync settings."""
        engine = self.engine(config, secret)
        try:
            with engine.connect() as conn:
                insp = inspect(conn)
                schemas = self._schemas(insp, config)
                chosen = schema if schema in schemas else self._default_schema(config)
                tables = [self._describe(insp, chosen, name)
                          for name in self._tables(insp, chosen)[:MAX_TABLES]]
        finally:
            engine.dispose()
        return {"schemas": schemas, "schema": chosen, "tables": tables}

    def _schemas(self, insp, config: dict) -> list[str]:
        return [s for s in insp.get_schema_names()
                if s not in self.system_schemas and not s.startswith("pg_")]

    def _default_schema(self, config: dict) -> str:
        raise NotImplementedError

    def _tables(self, insp, schema: str) -> list[str]:
        return sorted(insp.get_table_names(schema=schema))

    def _describe(self, insp, schema: str, table: str) -> dict[str, Any]:
        columns = [{"name": c["name"], "type": str(c["type"]), "nullable": c["nullable"]}
                   for c in insp.get_columns(table, schema=schema)]
        primary_key = insp.get_pk_constraint(table, schema=schema).get("constrained_columns") \
            or []
        cursor = suggest_cursor(columns)
        mode = "merge" if primary_key and cursor else "append" if cursor else "full"
        return {"name": table, "columns": columns, "primaryKey": primary_key,
                "suggestedCursor": cursor, "suggestedMode": mode}


def suggest_cursor(columns: list[dict[str, Any]]) -> str | None:
    """A non-null time column that looks like "last changed", if the table has one."""
    candidates = {c["name"].lower(): c for c in columns
                  if any(t in c["type"].upper() for t in TIME_TYPES)}
    for name in CURSOR_NAMES:
        column = candidates.get(name)
        if column is not None:
            return column["name"]
    return None


class PostgresSource(SqlSource):
    id = "postgres"
    title = "PostgreSQL"
    description = "Copy tables from a PostgreSQL database (version 12 or newer)."
    default_port = 5432
    ssl_modes = ("disable", "prefer", "require", "verify-ca", "verify-full")
    system_schemas = ("information_schema",)
    version_sql = "SHOW server_version"

    def url(self, config: dict, secret: dict | None) -> URL:
        return URL.create("postgresql+psycopg", username=config["username"],
                          password=(secret or {}).get("password", ""), host=config["host"],
                          port=config["port"], database=config["database"])

    def connect_args(self, config: dict) -> dict[str, Any]:
        return {"connect_timeout": CONNECT_TIMEOUT, "sslmode": config["sslmode"],
                "application_name": "pipecrate"}

    def _default_schema(self, config: dict) -> str:
        return "public"


class MySQLSource(SqlSource):
    id = "mysql"
    title = "MySQL"
    description = "Copy tables from MySQL 5.7+ or MariaDB 10.3+."
    default_port = 3306
    ssl_modes = ("disable", "require")
    version_sql = "SELECT VERSION()"

    def url(self, config: dict, secret: dict | None) -> URL:
        return URL.create("mysql+pymysql", username=config["username"],
                          password=(secret or {}).get("password", ""), host=config["host"],
                          port=config["port"], database=config["database"],
                          query={"charset": "utf8mb4"})

    def connect_args(self, config: dict) -> dict[str, Any]:
        args: dict[str, Any] = {"connect_timeout": CONNECT_TIMEOUT}
        if config["sslmode"] != "disable":
            # TLS without certificate verification (no CA configured). MySQL 8 serves TLS
            # by default; choose "disable" for servers without it (e.g. default MariaDB).
            args["ssl"] = {"check_hostname": False}
        return args

    def _schemas(self, insp, config: dict) -> list[str]:
        return [config["database"]]  # a MySQL "schema" is the database itself

    def _default_schema(self, config: dict) -> str:
        return config["database"]


class SqlServerSource(SqlSource):
    """Microsoft SQL Server 2016+ and Azure SQL, through pymssql (FreeTDS, LGPL-2.1)."""

    id = "sqlserver"
    title = "SQL Server"
    description = "Copy tables from Microsoft SQL Server 2016+ or Azure SQL Database."
    default_port = 1433
    # FreeTDS encryption: off, request (encrypt when the server offers it), require.
    ssl_modes = ("disable", "request", "require")
    system_schemas = ("sys", "INFORMATION_SCHEMA", "guest")
    version_sql = "SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(64))"
    ENCRYPTION = {"disable": "off", "request": "request", "require": "require"}

    def url(self, config: dict, secret: dict | None) -> URL:
        return URL.create("mssql+pymssql", username=config["username"],
                          password=(secret or {}).get("password", ""), host=config["host"],
                          port=config["port"], database=config["database"])

    def connect_args(self, config: dict) -> dict[str, Any]:
        return {"login_timeout": CONNECT_TIMEOUT, "timeout": 0, "appname": "pipecrate",
                "encryption": self.ENCRYPTION[config["sslmode"]], "read_only": True,
                "charset": "UTF-8", "tds_version": "7.4"}

    def _schemas(self, insp, config: dict) -> list[str]:
        # Fixed database roles each own a schema (db_owner, db_datareader, ...): not data.
        return [s for s in insp.get_schema_names()
                if s not in self.system_schemas and not s.startswith("db_")]

    def _default_schema(self, config: dict) -> str:
        return "dbo"
