"""SQL Server source: connection settings, schemas, and the form (D-029)."""

from __future__ import annotations

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.sources import catalog, registry
from pipecrate.sources.sql import SqlServerSource

from app_helpers import app_parts  # noqa: F401 - fixture

CONFIG = {"host": "sql.example.com", "port": 1433, "database": "Sales", "username": "reader",
          "sslmode": "require"}


class FakeInspector:
    def get_schema_names(self):
        return ["dbo", "sales", "sys", "INFORMATION_SCHEMA", "guest", "db_owner",
                "db_datareader"]


def test_connections_are_read_only_encrypted_and_identified(app_parts):
    _, _, settings = app_parts
    source = SqlServerSource()
    config, secret = source.parse(CONFIG, {"password": "pw"}, None, settings)
    assert config["sslmode"] == "require" and secret == {"password": "pw"}
    args = source.connect_args(config)
    assert args["encryption"] == "require" and args["read_only"] is True
    assert args["appname"] == "pipecrate" and args["login_timeout"] == 5
    assert source.connect_args({**config, "sslmode": "disable"})["encryption"] == "off"
    url = source.url(config, secret)
    assert (url.drivername, url.host, url.port, url.database) == (
        "mssql+pymssql", "sql.example.com", 1433, "Sales")
    assert source.target(config) == "sql.example.com:1433 · Sales"
    assert source.secrets(config, secret, settings) == ["pw"]
    with pytest.raises(ConfigError) as caught:
        source.parse({**CONFIG, "sslmode": "verify-full"}, {"password": "pw"}, None, settings)
    assert "sslmode" in caught.value.fields


def test_role_and_system_schemas_are_hidden():
    source = SqlServerSource()
    assert source._schemas(FakeInspector(), CONFIG) == ["dbo", "sales"]
    assert source._default_schema(CONFIG) == "dbo"


def test_sql_server_is_offered(app_parts):
    _, _, settings = app_parts
    assert "sqlserver" in registry()
    [entry] = [t for t in catalog(settings)["types"] if t["id"] == "sqlserver"]
    assert entry["available"] and [f["name"] for f in entry["fields"]] == [
        "host", "port", "database", "username", "password", "sslmode"]
