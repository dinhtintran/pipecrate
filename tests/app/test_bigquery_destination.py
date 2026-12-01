"""BigQuery setup and worker routing with local, synthetic credentials."""

import json
from types import SimpleNamespace

import dlt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.api_core.exceptions import Forbidden
from google.cloud import bigquery

from pipecrate.db import Destination, Run
from pipecrate.destinations.bigquery import SCOPE
from pipecrate.security import Vault
from pipecrate.worker import execute

from app_helpers import app_parts, queue_run  # noqa: F401 - fixture


@pytest.fixture
def bigquery_form(monkeypatch):
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    fake = SimpleNamespace(calls=[], location="EU", jobs_allowed=True)

    class Client:
        def __init__(self, *, project, location, credentials):
            assert project == "test-warehouse" and location == "EU"
            assert credentials.service_account_email == "loader@example.invalid"
            assert credentials.scopes == [SCOPE]

        def get_dataset(self, dataset_ref, **kwargs):
            fake.calls.append(("get", dataset_ref))
            return SimpleNamespace(location=fake.location)

        def query(self, sql, *, job_config, **kwargs):
            assert sql == "SELECT 1" and job_config.dry_run and not job_config.use_query_cache
            fake.calls.append(("dry run", sql))
            if not fake.jobs_allowed:
                raise Forbidden("Test response must stay private.")

        def close(self):
            pass

    monkeypatch.setattr(bigquery, "Client", Client)
    form = {
        "name": "Cloud warehouse", "type": "bigquery",
        "config": {"project": "test-warehouse", "schema": "Raw_Import", "location": "eu"},
        "secret": {"credentials": json.dumps({
            "type": "service_account", "client_email": "loader@example.invalid",
            "private_key": pem, "token_uri": "https://ignored.example.invalid/token",
        })},
    }
    return form, fake, pem


def test_bigquery_destination_checks_and_stores_credentials(app_parts, bigquery_form):
    client, db, settings = app_parts
    form, fake, pem = bigquery_form
    response = client.post("/api/destinations", json=form)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["target"] == "test-warehouse.Raw_Import · EU"
    assert saved["test"]["ok"] and saved["hasSecret"]
    assert "PRIVATE KEY" not in response.text
    assert fake.calls == [("get", "test-warehouse.Raw_Import"),
                          ("get", "test-warehouse.Raw_Import_staging"), ("dry run", "SELECT 1")]

    destination_id = saved["id"]
    with db.session() as session:
        row = session.get(Destination, destination_id)
        assert "PRIVATE KEY" not in row.secret and "credentials" not in row.config
        key = Vault(settings.secret_key).decrypt(row.secret)
        assert key["private_key"] == pem
        assert key["token_uri"] == "https://oauth2.googleapis.com/token"

    fake.location = "US"
    fake.calls.clear()
    failed = client.post(f"/api/destinations/{destination_id}/test").json()["test"]
    assert not failed["ok"] and "is in US" in failed["message"]
    assert len(fake.calls) == 2
    fake.location = "EU"
    fake.jobs_allowed = False
    edited = client.put(f"/api/destinations/{destination_id}", json={**form, "secret": None})
    assert edited.status_code == 200
    assert "BigQuery Job User" in edited.json()["test"]["message"]
    assert "must stay private" not in edited.text

    rejected = client.post("/api/destinations", json={
        **form, "config": {**form["config"], "stagingDataset": "raw_import"},
    })
    assert rejected.status_code == 422
    assert "stagingDataset" in rejected.json()["detail"]["fields"]


def test_worker_loads_into_the_configured_bigquery_datasets(app_parts, bigquery_form, monkeypatch):
    client, db, settings = app_parts
    form, _, _ = bigquery_form
    destination = client.post("/api/destinations", json={
        **form, "config": {**form["config"], "stagingDataset": "Raw_Stage"},
    }).json()
    source = client.post("/api/sources", json={
        "name": "Orders CSV", "type": "csv", "config": {},
        "secret": {"file": "id,name\n001,Ada\n", "fileName": "orders.csv"},
    }).json()
    connection = client.post("/api/connections", json={
        "name": "Orders to BigQuery", "sourceId": source["id"],
        "destinationId": destination["id"],
        "config": {"schema": "file", "tablePrefix": "orders_",
                   "tables": [{"name": "data", "mode": "full"}]},
    })
    assert connection.status_code == 201, connection.text

    make_pipeline = dlt.pipeline

    def pipeline(**kwargs):
        actual = make_pipeline(**kwargs)
        destination_client = actual.destination_client()
        sql_client = destination_client.sql_client
        assert sql_client.fully_qualified_dataset_name(quote=False) == "test-warehouse.Raw_Import"
        assert sql_client.staging_dataset_name == "Raw_Stage" and sql_client.location == "EU"
        assert destination_client.config.replace_strategy == "insert-from-staging"

        def run(source, **kwargs):
            assert source.resources["data"].table_name == "orders_data"
            assert source.resources["data"].write_disposition == "replace"
            assert list(source.resources["data"]) == [{"id": "001", "name": "Ada"}]
            return SimpleNamespace(has_failed_jobs=False)

        return SimpleNamespace(
            run=run,
            last_trace=SimpleNamespace(last_normalize_info=SimpleNamespace(
                row_counts={"orders_data": 1},
            )),
        )

    monkeypatch.setattr(dlt, "pipeline", pipeline)
    run_id = queue_run(db, connection.json()["id"])
    assert execute(run_id, settings, db) == "succeeded"
    with db.session() as session:
        assert session.get(Run, run_id).tables == {"orders_data": 1}
