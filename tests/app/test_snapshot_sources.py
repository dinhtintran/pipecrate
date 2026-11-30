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
    assert table["supportedModes"] == ["full", "merge"] and table["keyed"]
    assert table["startCell"] == "A1"

    def connect(tables):
        return client.post("/api/connections", json={
            "name": "Orders", "sourceId": source_id, "destinationId": destination["id"],
            "config": {"schema": "file", "tables": tables}})

    assert connect([{"name": "data", "mode": "append", "cursor": "ma_don"}]).json()[
        "detail"]["fields"] == {"tables": "CSV Upload supports Replace and Update by key."}
    assert connect([{"name": "data", "mode": "merge", "cursor": "ma_don"}]).json()[
        "detail"]["fields"] == {"tables": "Update by key needs the key column(s) of each table."}
    made = connect([{"name": "data", "mode": "merge", "key": ["ma_don", "ma_don"],
                     "options": {"startCell": "A1", "types": "auto", "dates": "dmy"}}])
    assert made.status_code == 201, made.text
    assert made.json()["config"]["tables"] == [{
        "name": "data", "mode": "merge", "cursor": None, "key": ["ma_don"],
        "options": {"startCell": "A1", "types": "auto", "dates": "dmy"}}]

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


SHEET_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcd"


def test_google_sheets_signs_in_with_a_key_and_reads_tabs_chosen_per_connection(setup,
                                                                               monkeypatch):
    client, _, settings, _, _ = setup
    client.app.state.settings = replace(settings, google_sheets_enabled=True)
    calls = []
    status = {"code": 200}

    def send(_session, request, **kwargs):
        calls.append(request)
        response = Response()
        response.request, response.url = request, request.url
        if request.url == TOKEN_URL:
            response.status_code, body = 200, {"access_token": "test-access-token",
                                               "expires_in": 3600}
        elif "/values/" in request.url:
            response.status_code = status["code"]
            body = {"values": [["Báo cáo tháng 6"], [], ["Product ID", "Name", "Price"],
                               ["001", "Cà phê", 145000], ["002", "Trà", 98000.5]]}
        else:
            response.status_code = status["code"]
            body = {"sheets": [{"properties": {"title": "June Orders"}},
                               {"properties": {"title": "Ghi chú"}}]}
        response._content = json.dumps(body).encode()
        response._content_consumed = True
        return response

    monkeypatch.setattr(Session, "send", send)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    body = {"name": "Importer", "type": "google-sheets", "config": {},
            "secret": {"credentials": json.dumps({
                "type": "service_account", "client_email": "importer@example.invalid",
                "private_key": pem, "token_uri": "https://ignored.example.invalid/token",
            })}}
    created = client.post("/api/sources", json=body)
    assert created.status_code == 201, created.text
    source = created.json()
    assert source["config"] == {"serviceAccount": "importer@example.invalid"}
    assert source["test"]["ok"]
    assert "importer@example.invalid as Viewer" in source["test"]["checks"][0]["detail"]
    assert "PRIVATE KEY" not in created.text
    [token_request] = calls  # the test only signs in; spreadsheets are chosen later
    assert token_request.url == TOKEN_URL
    [assertion] = parse_qs(token_request.body.decode())["assertion"]
    assert jwt.decode(assertion, verify=False)["scope"] == READ_SCOPE
    assert client.put(f"/api/sources/{source['id']}", json={**body, "secret": {}}).json()[
        "test"]["ok"]  # the saved key is reused

    path = f"/api/connections/sources/{source['id']}/discover"
    empty = client.get(path).json()
    assert empty["tables"] == [] and "importer@example.invalid" in empty["schemaPrompt"]["help"]
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit#gid=0"
    found = client.get(path, params={"schema": url}).json()
    assert found["schema"] == SHEET_ID
    assert [(t["name"], t["title"]) for t in found["tables"]] == [
        ("june_orders", "June Orders"), ("ghi_chu", "Ghi chú")]
    june = found["tables"][0]
    assert june["startCell"] == "A1"  # the title row is the first row with text
    values_request = next(r for r in calls if "/values/" in r.url)
    assert values_request.url.startswith(f"{SHEETS_URL}/{SHEET_ID}/values/%27June%20Orders%27")
    assert "UNFORMATTED_VALUE" in values_request.url

    from pipecrate.sources.sheets import SheetsSource

    secret = {**json.loads(body["secret"]["credentials"]), "token_uri": TOKEN_URL}
    table = {"name": "june_orders", "mode": "merge", "key": ["product_id"],
             "options": {"startCell": "A3", "types": "auto", "dates": "dmy"}}
    with SheetsSource().extract({}, secret, SHEET_ID, [table]) as extracted:
        rows = list(extracted.resources["june_orders"])
    assert rows == [{"product_id": "001", "name": "Cà phê", "price": 145000.0},
                    {"product_id": "002", "name": "Trà", "price": 98000.5}]

    status["code"] = 403
    denied = client.get(path, params={"schema": SHEET_ID})
    assert denied.status_code >= 400 and "importer@example.invalid" in denied.text
