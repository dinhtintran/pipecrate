"""CSV upload, Google Sheets setup, discovery, and snapshot loading contracts."""

import json
from dataclasses import replace
from urllib.parse import parse_qs

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import jwt
from requests import Response, Session

from pipecrate.db import Source
from pipecrate.security import Vault
from pipecrate.sources.sheets import READ_SCOPE, SHEETS_URL, TOKEN_URL

from app_helpers import app_parts, setup  # noqa: F401 - fixtures


def test_csv_upload_is_write_only_and_rejects_invalid_replacements(setup):
    client, db, settings, _, destination = setup
    csv = "Mã đơn,Tên hàng\r\n001,\"Cà phê, sữa\"\r\n"
    body = {"name": "Orders CSV", "type": "csv", "config": {},
            "secret": {"file": csv, "fileName": "orders.csv"}}
    created = client.post("/api/sources", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["test"]["ok"] and "Cà phê" not in created.text
    source_id = created.json()["id"]
    with db.session() as session:
        source = session.get(Source, source_id)
        assert csv not in source.secret
        assert Vault(settings.secret_key).decrypt(source.secret)["file"] == csv

    result = client.get(f"/api/connections/sources/{source_id}/discover").json()
    [table] = result["tables"]
    assert result["schema"] == "file"
    assert [column["name"] for column in table["columns"]] == ["ma_don", "ten_hang"]
    assert table["supportedModes"] == ["full"]
    assert client.post("/api/connections", json={
        "name": "Invalid incremental", "sourceId": source_id, "destinationId": destination["id"],
        "config": {"schema": "file", "tables": [
            {"name": "data", "mode": "append", "cursor": "ma_don"}]},
    }).json()["detail"]["fields"] == {"tables": "CSV Upload supports Replace only."}

    for malformed in ("x,x\n1,2\n", "x,y\n1\n", "x,y\n1,\"bad\n"):
        rejected = client.put(f"/api/sources/{source_id}", json={
            **body, "secret": {"file": malformed, "fileName": "invalid.csv"},
        })
        assert rejected.status_code == 422 and "file" in rejected.json()["detail"]["fields"]
    updated = client.put(f"/api/sources/{source_id}", json={
        **body, "name": "Orders CSV v2", "secret": {},
    })
    assert updated.status_code == 200 and updated.json()["test"]["ok"]
    assert updated.json()["config"]["fileName"] == "orders.csv"
    assert "Cà phê" not in client.get(f"/api/sources/{source_id}").text


def test_google_sheets_is_disabled_by_default(setup):
    client, _, _, _, _ = setup
    types = {entry["id"]: entry for entry in client.get("/api/source-types").json()["types"]}
    assert types["csv"]["available"] and not types["google-sheets"]["available"]
    response = client.post("/api/sources", json={
        "name": "Sheet", "type": "google-sheets", "config": {}, "secret": None,
    })
    assert response.status_code == 422
    assert "disabled" in response.json()["detail"]["fields"]["type"]


def test_google_sheets_preview_uses_read_only_auth_and_reuses_the_key(setup, monkeypatch):
    client, _, settings, _, _ = setup
    client.app.state.settings = replace(settings, google_sheets_enabled=True)
    calls = []
    status = 200

    def send(_session, request, **kwargs):
        calls.append(request)
        response = Response()
        response.request = request
        response.url = request.url
        response.status_code = 200 if request.url == TOKEN_URL else status
        values = {"access_token": "test-access-token", "expires_in": 3600}
        if request.url != TOKEN_URL:
            values = {"values": [["Product ID", "Name"], ["001"], ["002", "Example"]]}
        response._content = json.dumps(values).encode()
        response._content_consumed = True
        return response

    monkeypatch.setattr(Session, "send", send)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    body = {"name": "Sheet", "type": "google-sheets",
            "config": {"spreadsheet": "https://docs.google.com/spreadsheets/d/abc_123/edit",
                       "tab": "June Orders"},
            "secret": {"credentials": json.dumps({
                "type": "service_account", "client_email": "importer@example.invalid",
                "private_key": pem, "token_uri": "https://ignored.example.invalid/token",
            })}}
    created = client.post("/api/sources", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["test"]["ok"] and "PRIVATE KEY" not in created.text
    assert created.json()["config"]["spreadsheet"] == "abc_123"
    source_id = created.json()["id"]
    [token_request, sheets_request] = calls
    assert token_request.url == TOKEN_URL
    [assertion] = parse_qs(token_request.body.decode())["assertion"]
    assert jwt.decode(assertion, verify=False)["scope"] == READ_SCOPE
    assert sheets_request.url.startswith(f"{SHEETS_URL}/abc_123/values/%27June%20Orders%27?")
    assert sheets_request.headers["Authorization"] == "Bearer test-access-token"
    updated = client.put(f"/api/sources/{source_id}", json={**body, "secret": {}})
    assert updated.status_code == 200 and updated.json()["test"]["ok"], updated.text
    discovery = client.get(f"/api/connections/sources/{source_id}/discover")
    assert discovery.status_code == 200
    [table] = discovery.json()["tables"]
    assert table["columns"][0]["name"] == "product_id" and table["suggestedMode"] == "full"

    status = 403
    failed = client.post(f"/api/sources/{source_id}/test").json()["test"]
    assert not failed["ok"] and "Viewer" in failed["message"]
