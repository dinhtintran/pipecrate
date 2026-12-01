"""Google Cloud Storage, Azure Data Lake Storage and Fabric Lakehouse destinations (D-033):
settings, saved secrets, checks and dlt targets. Real cloud accounts are not used here."""

import pytest

from pipecrate.connectors import ConfigError
from pipecrate.destinations import azure, gcs
from pipecrate.destinations.azure import AdlsDestination, FabricDestination
from pipecrate.destinations.gcs import GcsDestination
from pipecrate.sources import SourceReadError, google

KEY = {"client_email": "loader@my-project.iam.gserviceaccount.com", "private_key": "x",
       "token_uri": google.TOKEN_URL}
TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "66666666-7777-8888-9999-000000000000"


def test_gcs_settings_checks_and_target(monkeypatch):
    dest = GcsDestination()
    config, secret = dest.parse({"bucket": "my-data", "prefix": "team"}, None, KEY, None)
    assert config == {"bucket": "my-data", "prefix": "team", "schema": "raw",
                      "serviceAccount": KEY["client_email"]}
    assert dest.target(config) == "gs://my-data/team/raw"
    with pytest.raises(ConfigError) as caught:
        dest.parse({"bucket": "My_Bucket!"}, None, KEY, None)
    assert "bucket" in caught.value.fields
    with pytest.raises(ConfigError) as caught:  # not a service account address
        dest.parse({"bucket": "my-data"}, None, {**KEY, "client_email": "me@gmail.com"}, None)
    assert "credentials" in caught.value.fields

    calls = []

    def call(method, url, key, scope, *, what, denied, params=None, body=None):
        calls.append((url, params))
        if "blocked" in url:
            raise SourceReadError(denied.format(email=key["client_email"]))
        return {}

    monkeypatch.setattr(google, "call", call)
    assert dest.test(config, secret, None).ok
    assert calls[0] == (f"{gcs.API}/my-data/o", {"prefix": "team/raw/", "maxResults": 1,
                                                 "fields": "items/name"})
    failed = dest.test({**config, "bucket": "blocked"}, secret, None)
    assert not failed.ok and "loader@my-project" in failed.checks[0].detail
    target, dataset = dest.dlt_target(config, secret, None)
    assert dataset == "raw" and target.config_params["bucket_url"] == "gs://my-data/team"
    assert target.config_params["credentials"]["project_id"] == "my-project"


def test_adls_settings_switch_between_key_and_service_principal():
    dest = AdlsDestination()
    base = {"account": "mylake", "container": "raw-data"}
    config, secret = dest.parse(base, {"accountKey": "k1"}, None, None)
    assert config == {**base, "schema": "raw", "auth": "Account key"} and secret == {
        "accountKey": "k1"}
    assert dest.parse(base, {"accountKey": ""}, secret, None)[1] == {"accountKey": "k1"}
    principal = {**base, "auth": "Service principal", "tenantId": TENANT, "clientId": CLIENT}
    with pytest.raises(ConfigError) as caught:  # the saved account key is not a client secret
        dest.parse(principal, {}, secret, None)
    assert caught.value.fields == {"clientSecret": "Required."}
    config, secret = dest.parse(principal, {"clientSecret": "s1"}, {"accountKey": "k1"}, None)
    assert secret == {"clientSecret": "s1"}  # the old key is dropped
    with pytest.raises(ConfigError) as caught:
        dest.parse({**base, "auth": "Service principal"}, {"clientSecret": "s"}, None, None)
    assert set(caught.value.fields) == {"tenantId", "clientId"}
    for bad in ({"account": "My-Lake"}, {"container": "a--b"}, {"container": "ab"}):
        with pytest.raises(ConfigError):
            dest.parse({**base, **bad}, {"accountKey": "k"}, None, None)
    target, dataset = dest.dlt_target(config, secret, None)
    assert target.config_params["bucket_url"] == "az://raw-data" and dataset == "raw"
    assert target.config_params["credentials"]["azure_client_secret"] == "s1"


def test_fabric_writes_delta_tables_into_the_lakehouse_tables_folder():
    dest = FabricDestination()
    base = {"workspace": "Sales_Analytics", "lakehouse": "raw_lakehouse", "tenantId": TENANT,
            "clientId": CLIENT}
    config, secret = dest.parse(base, {"clientSecret": "s1"}, None, None)
    assert config["schema"] == "dbo" and dest.table_format == "delta"
    assert dest.target(config) == "Sales_Analytics / raw_lakehouse.Lakehouse / Tables/dbo"
    target, dataset = dest.dlt_target(config, secret, None)
    assert target.config_params["bucket_url"] == (
        "abfss://Sales_Analytics@onelake.dfs.fabric.microsoft.com/raw_lakehouse.Lakehouse/Tables")
    assert dataset == "dbo"
    by_id = {**base, "workspace": TENANT, "lakehouse": CLIENT}
    assert azure.lakehouse_path(dest.parse(by_id, {"clientSecret": "s"}, None, None)[0]) == CLIENT
    for bad in ({"workspace": "Sales Analytics"}, {"schema": "Sales"}, {"tenantId": ""}):
        with pytest.raises(ConfigError):
            dest.parse({**base, **bad}, {"clientSecret": "s"}, None, None)
    with pytest.raises(ConfigError) as caught:
        dest.parse(base, {}, None, None)
    assert caught.value.fields == {"clientSecret": "Required."}
