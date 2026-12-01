"""SQL Server 2016+ and Azure SQL destination, through dlt's SQLAlchemy destination with
pymssql (FreeTDS, LGPL-2.1), as the SQL Server source. No Microsoft ODBC driver (D-032).

Tables land in a schema of the chosen database; Upsert stages rows in `<schema>_staging`
of the same database. Text is stored as nvarchar, so Vietnamese and other Unicode text
keeps its characters.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipecrate.connectors import Check, ConfigError, TestResult, explain
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

CONNECT_TIMEOUT = 5
HOST = r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$"
NAME = r"^[A-Za-z_][A-Za-z0-9_]{0,115}$"
ENCRYPTION = {"disable": "off", "request": "request", "require": "require"}
HINTS = {
    "host": "Enter a host name or an IP address.",
    "port": "Enter a port between 1 and 65535.",
    "database": "Use letters, digits and _, starting with a letter or _.",
    "schema": "Use letters, digits and _, starting with a letter or _.",
    "username": "Use up to 128 characters without spaces.",
    "sslmode": "Choose disable, request or require.",
}


class SqlServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(max_length=253, pattern=HOST)
    port: int = Field(default=1433, ge=1, le=65535)
    database: str = Field(pattern=NAME)
    schema_name: str = Field(alias="schema", default="raw", pattern=NAME)
    username: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")
    sslmode: Literal["disable", "request", "require"] = "require"


class SqlServerSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=1024)


class SqlServerDestination:
    id = "sqlserver"
    title = "SQL Server"
    description = "Load into Microsoft SQL Server 2016+ or Azure SQL Database."
    fields = (
        FormField("host", "Host", required=True, placeholder="myserver.database.windows.net"),
        FormField("port", "Port", kind="number", default=1433),
        FormField("database", "Database", required=True, placeholder="analytics",
                  help="Create it first."),
        FormField("schema", "Schema", default="raw",
                  help="Tables land here; Upsert stages rows in this schema followed by "
                       "_staging. Both are created on the first load if the user may."),
        FormField("username", "Username", required=True),
        FormField("password", "Password", kind="password", required=True, secret=True),
        FormField("sslmode", "Encryption", kind="select", default="require",
                  options=("disable", "request", "require"),
                  help="Azure SQL needs require. Use disable only on a private network."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = SqlServerConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, HINTS) from exc
        given = {k: v for k, v in (secret or {}).items() if v not in (None, "")}
        try:
            stored = SqlServerSecret.model_validate({**(stored_secret or {}), **given}
                                                    ).model_dump()
        except ValidationError as exc:
            raise ConfigError({"password": "Required."}) from exc
        return parsed.model_dump(by_alias=True), stored

    def target(self, config: dict) -> str:
        return f"{config['host']}:{config['port']} · {config['database']} · " \
               f"schema {config['schema']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("password", "")]

    def _connect_args(self, config: dict) -> dict:
        return {"login_timeout": CONNECT_TIMEOUT, "timeout": 0, "appname": "pipecrate",
                "encryption": ENCRYPTION[config["sslmode"]], "charset": "UTF-8",
                "tds_version": "7.4"}

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        import pymssql

        password = (secret or {}).get("password", "")
        try:
            conn = pymssql.connect(server=config["host"], port=config["port"],
                                   user=config["username"], password=password,
                                   database=config["database"], **self._connect_args(config))
        except pymssql.Error as exc:
            return TestResult(False, [Check("connect", "Connect and sign in", False,
                                            _explain(exc, config, password))])
        checks: list[Check] = []
        with conn:
            cursor = conn.cursor()
            cursor.execute("SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(64))")
            checks.append(Check("connect", "Connect and sign in", True,
                                f"Connected to SQL Server {cursor.fetchone()[0]}."))
            schema = config["schema"]
            cursor.execute("SELECT HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE TABLE')")
            can_table = cursor.fetchone()[0] == 1
            for key, label, name in (("schema", "Schema", schema),
                                     ("staging", "Staging schema", f"{schema}_staging")):
                checks.append(_schema_check(cursor, key, label, name, can_table))
        return TestResult(all(c.ok for c in checks), checks)

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import sqlalchemy as sqlalchemy_destination
        from sqlalchemy import create_engine
        from sqlalchemy.engine import URL

        url = URL.create("mssql+pymssql", username=config["username"],
                         password=(secret or {}).get("password", ""), host=config["host"],
                         port=config["port"], database=config["database"])
        engine = create_engine(url, connect_args=self._connect_args(config), pool_pre_ping=True)
        return sqlalchemy_destination(credentials=engine), config["schema"]


def _schema_check(cursor, key: str, label: str, schema: str, can_table: bool) -> Check:
    """Read-only: the schema exists and the user may alter it, or may create it."""
    cursor.execute("SELECT SCHEMA_ID(%s)", (schema,))
    if cursor.fetchone()[0] is None:
        cursor.execute("SELECT HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE SCHEMA')")
        ok = can_table and cursor.fetchone()[0] == 1
        return Check(key, label, ok,
                     f"Schema {schema} does not exist yet; it will be created on the first "
                     "load." if ok else
                     f"Schema {schema} does not exist and the user cannot create it. Create it, "
                     "or grant CREATE SCHEMA and CREATE TABLE on the database.")
    cursor.execute("SELECT HAS_PERMS_BY_NAME(%s, 'SCHEMA', 'ALTER')", (schema,))
    ok = can_table and cursor.fetchone()[0] == 1
    return Check(key, label, ok,
                 f"Can create tables in schema {schema}." if ok else
                 f"The user cannot create tables in schema {schema}. Grant CREATE TABLE on the "
                 f"database and ALTER, INSERT, UPDATE, DELETE and SELECT on schema {schema}.")


def _explain(exc: Exception, config: dict, password: str) -> str:
    text = str(exc)
    if "18456" in text or "Login failed" in text:
        return "Wrong username or password, or no access to this database."
    if "4060" in text:
        return f"Cannot open database {config['database']}. Check its name and the user's access."
    return explain(text, config["host"], config["port"], [password])
