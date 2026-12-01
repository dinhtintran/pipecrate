"""ClickHouse destination: a self-hosted server or ClickHouse Cloud (D-031).

Tables land directly in the chosen database (`analytics.shop_orders`): dlt's dataset is
left empty, so names carry no dataset prefix. Upsert stages rows in `_staging__<table>`
in the same database, then deletes and inserts (lightweight deletes). dlt queries over the
native protocol and inserts over HTTP, so both ports must be reachable.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

CONNECT_TIMEOUT = 5
HOST = r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$"
NAME = r"^[A-Za-z_][A-Za-z0-9_]{0,62}$"
CHECK_TABLE = "_pipecrate_check"
HINTS = {
    "host": "Enter a host name or an IP address.",
    "port": "Enter a port between 1 and 65535.",
    "httpPort": "Enter a port between 1 and 65535.",
    "schema": "Use letters, digits and _, starting with a letter or _.",
    "username": "Use letters, digits and _, starting with a letter or _.",
}


class ClickHouseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(max_length=253, pattern=HOST)
    port: int = Field(default=9440, ge=1, le=65535)
    httpPort: int = Field(default=8443, ge=1, le=65535)
    tls: Literal["require", "disable"] = "require"
    database: str = Field(alias="schema", default="default", pattern=NAME)
    username: str = Field(default="default", pattern=NAME)


class ClickHouseSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(default="", max_length=1024)


class ClickHouseDestination:
    id = "clickhouse"
    title = "ClickHouse"
    description = "Load into a ClickHouse server or ClickHouse Cloud."
    fields = (
        FormField("host", "Host", doc="clickhouse-host", required=True,
                  placeholder="abc123.ap-southeast-1.aws.clickhouse.cloud"),
        FormField("tls", "TLS", kind="select", default="require", options=("require", "disable"),
                  help="ClickHouse Cloud needs TLS. Use disable only on a private network."),
        FormField("port", "Native port", kind="number", default=9440,
                  help="9440 with TLS, 9000 without."),
        FormField("httpPort", "HTTP port", kind="number", default=8443,
                  help="8443 with TLS, 8123 without. Used to insert rows."),
        FormField("schema", "Database", required=True, default="default",
                  help="Create it first. Tables land here with the connection's prefix."),
        FormField("username", "Username", required=True, default="default"),
        FormField("password", "Password", kind="password", secret=True,
                  help="Leave empty to keep the saved password."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = ClickHouseConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, HINTS) from exc
        given = (secret or {}).get("password")
        stored = ClickHouseSecret.model_validate(
            {"password": given if given not in (None, "") else
             (stored_secret or {}).get("password", "")}).model_dump()
        return parsed.model_dump(by_alias=True), stored

    def target(self, config: dict) -> str:
        return f"{config['host']}:{config['port']} · database {config['schema']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("password", "")]

    def _credentials(self, config: dict, secret: dict | None) -> dict:
        return {"host": config["host"], "port": config["port"], "http_port": config["httpPort"],
                "username": config["username"], "password": (secret or {}).get("password", ""),
                "database": config["schema"], "secure": 1 if config["tls"] == "require" else 0,
                "connect_timeout": CONNECT_TIMEOUT}

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        import clickhouse_connect
        from clickhouse_driver import Client
        from clickhouse_driver.errors import Error as NativeError

        password = (secret or {}).get("password", "")
        secure = config["tls"] == "require"
        database = config["schema"]
        checks: list[Check] = []
        try:
            client = clickhouse_connect.get_client(
                host=config["host"], port=config["httpPort"], username=config["username"],
                password=password, secure=secure, connect_timeout=CONNECT_TIMEOUT,
                send_receive_timeout=15)
        except Exception as exc:  # noqa: BLE001 - driver errors vary; shown cleaned
            checks.append(Check("http", "Connect over HTTP", False,
                                _hint(str(exc), config["host"], config["httpPort"], password)))
            return TestResult(False, checks)
        try:
            version = client.server_version
            checks.append(Check("http", "Connect over HTTP", True,
                                f"Connected to ClickHouse {version}."))
            if not client.command("SELECT count() FROM system.databases WHERE name = "
                                  "{db:String}", parameters={"db": database}):
                checks.append(Check("database", "Permission to create tables", False,
                                    f"Database {database} does not exist. Create it first."))
                return TestResult(False, checks)
            table = f"`{database}`.`{CHECK_TABLE}`"
            client.command(f"CREATE TABLE IF NOT EXISTS {table} (x UInt8) ENGINE = Memory")
            client.command(f"DROP TABLE IF EXISTS {table}")
            checks.append(Check("database", "Permission to create tables", True,
                                f"Can create tables in database {database}."))
        except Exception as exc:  # noqa: BLE001
            checks.append(Check("database", "Permission to create tables", False,
                                _hint(str(exc), config["host"], config["httpPort"], password)))
            return TestResult(False, checks)
        finally:
            client.close()

        native = Client(host=config["host"], port=config["port"], user=config["username"],
                        password=password, database=database, secure=secure, verify=True,
                        connect_timeout=CONNECT_TIMEOUT, send_receive_timeout=15)
        try:
            native.execute("SELECT 1")
            checks.append(Check("native", "Connect over the native port", True,
                                f"Port {config['port']} answers."))
        except (NativeError, OSError, EOFError) as exc:
            checks.append(Check("native", "Connect over the native port", False,
                                _hint(str(exc), config["host"], config["port"], password)))
        finally:
            native.disconnect()
        return TestResult(all(c.ok for c in checks), checks)

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import clickhouse

        destination = clickhouse(credentials=self._credentials(config, secret),
                                 dataset_table_separator="__")
        return destination, ""  # no dataset prefix: tables are named as in the connection


def _hint(message: str, host: str, port: int, password: str) -> str:
    raw = clean(message, [password])
    lowered = raw.lower()
    for needle, hint in (
        ("authentication failed", "Wrong username or password."),
        ("password is incorrect", "Wrong username or password."),
        ("not enough privileges", "The user cannot create tables in this database. "
                                  "Grant CREATE TABLE, INSERT, SELECT, ALTER and DROP on it."),
        ("unknown_database", "The database does not exist. Create it first."),
        ("timed out", f"No answer from {host}:{port}. Check the host, port and firewall."),
        ("connection refused", f"Nothing listens on {host}:{port}. Check the port and TLS."),
        ("name or service not known", f"Cannot find host {host}."),
        ("nodename nor servname", f"Cannot find host {host}."),
        ("ssl", "TLS failed. Check the TLS setting and that the port matches it."),
    ):
        if needle in lowered:
            return f"{hint} ({raw[:300]})"
    return raw[:400]
