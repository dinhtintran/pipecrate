"""ClickHouse, MySQL and SQL Server destinations: settings, saved passwords and dlt targets
(D-031, D-032). Loads against real servers are in tests/integration (test_more_destinations,
test_sqlserver)."""

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.destinations.clickhouse import ClickHouseDestination
from pipecrate.destinations.mysql import MySQLDestination
from pipecrate.destinations.sqlserver import SqlServerDestination

CLICKHOUSE = {"host": "ch.example.com", "schema": "analytics", "username": "loader"}
MYSQL = {"host": "db.example.com", "schema": "analytics", "username": "loader"}


def test_clickhouse_settings_keep_the_saved_password():
    dest = ClickHouseDestination()
    config, secret = dest.parse(CLICKHOUSE, {"password": "p1"}, None, None)
    assert config == {"host": "ch.example.com", "port": 9440, "httpPort": 8443, "tls": "require",
                      "schema": "analytics", "username": "loader"}
    assert dest.parse(CLICKHOUSE, {"password": ""}, secret, None)[1] == {"password": "p1"}
    assert dest.parse(CLICKHOUSE, {}, None, None)[1] == {"password": ""}  # default user
    for bad in ({"host": "bad host"}, {"schema": "a-b"}, {"port": 0}, {"tls": "maybe"}):
        with pytest.raises(ConfigError) as caught:
            dest.parse({**CLICKHOUSE, **bad}, None, None, None)
        assert set(caught.value.fields) == set(bad)
    assert dest.target(config) == "ch.example.com:9440 · database analytics"
    target, dataset = dest.dlt_target(config, secret, None)
    assert dataset == "" and target.destination_name == "clickhouse"  # no dataset prefix


def test_mysql_settings_need_a_separate_staging_database():
    dest = MySQLDestination()
    config, secret = dest.parse(MYSQL, {"password": "p1"}, None, None)
    assert config["stagingDatabase"] == "analytics_staging" and config["sslmode"] == "require"
    assert dest.parse(MYSQL, {}, secret, None)[1] == {"password": "p1"}
    with pytest.raises(ConfigError) as caught:
        dest.parse(MYSQL, {}, None, None)
    assert caught.value.fields == {"password": "Required."}
    with pytest.raises(ConfigError) as caught:
        dest.parse({**MYSQL, "stagingDatabase": "Analytics"}, {"password": "p"}, None, None)
    assert "stagingDatabase" in caught.value.fields
    with pytest.raises(ConfigError):
        dest.parse({**MYSQL, "schema": "a b"}, {"password": "p"}, None, None)
    target, dataset = dest.dlt_target(config, secret, None)
    assert dataset == "analytics" and target.destination_name == "sqlalchemy"
    assert dest.secrets(config, secret, None) == ["p1"]


def test_sql_server_settings_and_target():
    dest = SqlServerDestination()
    base = {"host": "sql.example.com", "database": "wh", "username": "loader"}
    config, secret = dest.parse(base, {"password": "p1"}, None, None)
    assert config == {**base, "port": 1433, "schema": "raw", "sslmode": "require"}
    assert dest.parse(base, {"password": ""}, secret, None)[1] == {"password": "p1"}
    with pytest.raises(ConfigError) as caught:
        dest.parse(base, {}, None, None)
    assert caught.value.fields == {"password": "Required."}
    for bad in ({"schema": "raw-data"}, {"sslmode": "maybe"}, {"database": ""}):
        with pytest.raises(ConfigError):
            dest.parse({**base, **bad}, {"password": "p"}, None, None)
    assert dest.target(config) == "sql.example.com:1433 · wh · schema raw"
    target, dataset = dest.dlt_target(config, secret, None)
    assert dataset == "raw" and target.destination_name == "sqlalchemy"
