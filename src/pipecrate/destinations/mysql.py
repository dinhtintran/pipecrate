"""MySQL 8 / MariaDB destination through dlt's SQLAlchemy destination (D-031).

A MySQL "schema" is a database, so loads need two databases, both created by the customer:
the one tables land in, and one for Upsert to stage rows in (default `<database>_staging`).
The user needs CREATE, DROP, ALTER, INSERT, UPDATE, DELETE and SELECT on both.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipecrate.connectors import Check, ConfigError, TestResult, explain
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

CONNECT_TIMEOUT = 5
HOST = r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$"
DATABASE = r"^[A-Za-z0-9_][A-Za-z0-9_$]{0,63}$"
CHECK_TABLE = "_pipecrate_check"
HINTS = {
    "host": "Enter a host name or an IP address.",
    "port": "Enter a port between 1 and 65535.",
    "schema": "Use letters, digits, _ or $ (up to 64 characters).",
    "stagingDatabase": "Use letters, digits, _ or $ (up to 64 characters).",
    "username": "Use up to 80 characters without spaces.",
    "sslmode": "Choose disable or require.",
}


class MySQLConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(max_length=253, pattern=HOST)
    port: int = Field(default=3306, ge=1, le=65535)
    database: str = Field(alias="schema", pattern=DATABASE)
    staging: str | None = Field(default=None, alias="stagingDatabase", pattern=DATABASE)
    username: str = Field(min_length=1, max_length=80, pattern=r"^\S+$")
    sslmode: Literal["disable", "require"] = "require"


class MySQLSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=1024)


class MySQLDestination:
    id = "mysql"
    title = "MySQL / MariaDB"
    description = "Load into MySQL 8 or MariaDB 10.6+."
    fields = (
        FormField("host", "Host", required=True, placeholder="db.example.com"),
        FormField("port", "Port", kind="number", default=3306),
        FormField("schema", "Database", required=True, placeholder="analytics",
                  help="Create it first. Tables land here with the connection's prefix."),
        FormField("stagingDatabase", "Staging database", placeholder="analytics_staging",
                  help="Create it too: Upsert stages rows there. Defaults to the database "
                       "followed by _staging."),
        FormField("username", "Username", required=True),
        FormField("password", "Password", kind="password", required=True, secret=True),
        FormField("sslmode", "SSL mode", kind="select", default="require",
                  options=("disable", "require"),
                  help="require encrypts the connection. Use disable only on a private network."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = MySQLConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, HINTS) from exc
        staging = parsed.staging or f"{parsed.database}_staging"
        if len(staging) > 64:
            raise ConfigError({"stagingDatabase": "Enter a staging database name."})
        if staging.casefold() == parsed.database.casefold():
            raise ConfigError({"stagingDatabase": "Choose a different database for staging."})
        given = {k: v for k, v in (secret or {}).items() if v not in (None, "")}
        try:
            stored = MySQLSecret.model_validate({**(stored_secret or {}), **given}).model_dump()
        except ValidationError as exc:
            raise ConfigError({"password": "Required."}) from exc
        return {**parsed.model_dump(by_alias=True), "stagingDatabase": staging}, stored

    def target(self, config: dict) -> str:
        return f"{config['host']}:{config['port']} · database {config['schema']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("password", "")]

    def _connect_args(self, config: dict) -> dict:
        args: dict = {"connect_timeout": CONNECT_TIMEOUT, "charset": "utf8mb4"}
        if config["sslmode"] == "require":
            # Encrypted without certificate verification (no CA configured), as for the
            # MySQL source.
            args["ssl"] = {"check_hostname": False}
        return args

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        import pymysql

        password = (secret or {}).get("password", "")
        checks: list[Check] = []
        try:
            conn = pymysql.connect(host=config["host"], port=config["port"],
                                   user=config["username"], password=password,
                                   **self._connect_args(config))
        except pymysql.MySQLError as exc:
            return TestResult(False, [Check("connect", "Connect and sign in", False,
                                            explain(str(exc), config["host"], config["port"],
                                                    [password]))])
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT VERSION()")
                version = cursor.fetchone()[0]
            server = "MariaDB" if "mariadb" in version.lower() else "MySQL"
            checks.append(Check("connect", "Connect and sign in", True,
                                f"Connected to {server} {version.split('-')[0]}."))
            for key, label, name in (("database", "Database", config["schema"]),
                                     ("staging", "Staging database", config["stagingDatabase"])):
                checks.append(_can_create(conn, key, label, name))
        return TestResult(all(c.ok for c in checks), checks)

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import sqlalchemy as sqlalchemy_destination
        from sqlalchemy import create_engine
        from sqlalchemy.engine import URL

        url = URL.create("mysql+pymysql", username=config["username"],
                         password=(secret or {}).get("password", ""), host=config["host"],
                         port=config["port"], database=config["schema"])
        engine = create_engine(url, connect_args=self._connect_args(config), pool_pre_ping=True)
        destination = sqlalchemy_destination(
            credentials=engine, staging_dataset_name_layout=config["stagingDatabase"])
        return destination, config["schema"]


def _can_create(conn, key: str, label: str, database: str) -> Check:
    """Create and drop a small table: proves the database exists and is writable."""
    import pymysql

    table = f"`{database}`.`{CHECK_TABLE}`"
    try:
        with conn.cursor() as cursor:
            cursor.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INT)")
            cursor.execute(f"DROP TABLE IF EXISTS {table}")
    except pymysql.MySQLError as exc:
        code = exc.args[0] if exc.args else 0
        detail = {
            1049: f"Database {database} does not exist. Create it first.",
            1044: f"The user has no access to {database}. Grant it on {database}.*.",
            1142: f"The user cannot create tables in {database}. Grant CREATE, DROP, ALTER, "
                  f"INSERT, UPDATE, DELETE and SELECT on {database}.*.",
        }.get(code, f"Could not create a table in {database}.")
        return Check(key, label, False, detail)
    return Check(key, label, True, f"Can create tables in {database}.")
