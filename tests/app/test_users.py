"""Users and roles: adding people, temporary passwords, what each role may do."""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from pipecrate import charts
from pipecrate import sql as engine
from pipecrate.db import MIGRATIONS, Database, User
from pipecrate.settings import Settings
from pipecrate.sources.sql import PostgresSource

from app_helpers import HEADERS, TABLES, app_parts, setup  # noqa: F401 - fixtures

NEW_PASSWORD = "a-long-enough-password"


def add(client, username, role):
    made = client.post("/api/users", json={"username": username, "role": role})
    assert made.status_code == 201, made.text
    return made.json()


def sign_in(client, username, password) -> TestClient:
    other = TestClient(client.app, headers=HEADERS)
    signed = other.post("/api/auth/login", json={"username": username, "password": password})
    assert signed.status_code == 200, signed.text
    return other


def ready(client, username, role) -> TestClient:
    """A signed-in user of that role who has chosen their own password."""
    temp = add(client, username, role)["temporaryPassword"]
    other = sign_in(client, username, temp)
    assert other.post("/api/auth/password", json={"current": temp,
                                                  "new": NEW_PASSWORD}).status_code == 200
    return other


def test_a_new_user_must_replace_the_temporary_password(app_parts):
    client, _, _ = app_parts
    made = add(client, "  Lan.Nguyen ", "editor")
    assert made["user"]["username"] == "lan.nguyen" and made["user"]["mustChangePassword"]
    temp = made["temporaryPassword"]
    assert len(temp) >= 12

    lan = sign_in(client, "lan.nguyen", temp)
    me = lan.get("/api/auth/me").json()
    assert me["role"] == "editor" and me["mustChangePassword"] is True
    blocked = lan.get("/api/connections")
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "password_change_required"
    assert lan.post("/api/auth/password", json={"current": temp,
                                                "new": NEW_PASSWORD}).status_code == 200
    assert lan.get("/api/auth/me").json()["mustChangePassword"] is False
    assert lan.get("/api/connections").status_code == 200

    assert client.post("/api/users", json={"username": "lan.nguyen",
                                           "role": "viewer"}).status_code == 409
    for bad in ("x", "9lives", "has space", "a" * 40):
        assert client.post("/api/users", json={"username": bad,
                                               "role": "viewer"}).status_code == 422, bad
    assert client.post("/api/users", json={"username": "ok", "role": "owner"}).status_code == 422


def test_what_each_role_may_do(app_parts):
    client, _, _ = app_parts
    viewer = ready(client, "vy", "viewer")
    editor = ready(client, "ed", "editor")
    dash = editor.post("/api/dashboards", json={"name": "Sales"})
    assert dash.status_code == 201

    # (method, path, body) -> who may: viewer, editor, admin
    checks = [
        ("GET", "/api/dashboards", None, (True, True, True)),
        ("GET", f"/api/dashboards/{dash.json()['id']}", None, (True, True, True)),
        ("POST", "/api/dashboards", {"name": "Other"}, (False, True, True)),
        ("GET", "/api/connections", None, (False, True, True)),
        ("GET", "/api/transformations", None, (False, True, True)),
        ("GET", "/api/runs", None, (False, True, True)),
        ("GET", "/api/queries", None, (False, True, True)),
        ("GET", "/api/notebooks", None, (False, True, True)),
        ("GET", "/api/sources", None, (False, False, True)),
        ("GET", "/api/destinations", None, (False, False, True)),
        ("GET", "/api/source-types", None, (False, False, True)),
        ("GET", "/api/destination-types", None, (False, False, True)),
        ("GET", "/api/connections/options", None, (False, True, True)),
        ("POST", "/api/sources", {"name": "X", "type": "postgres", "config": {}},
         (False, False, True)),
        ("GET", "/api/channels", None, (False, False, True)),
        ("GET", "/api/users", None, (False, False, True)),
        ("POST", "/api/users", {"username": "another", "role": "viewer"}, (False, False, True)),
        ("POST", "/api/tiles/preview", {"source": {"mode": "sql", "sql": "SELECT 1"},
                                      "viz": {"type": "kpi"}}, (False, True, True)),
        ("POST", "/api/sql/query", {"sql": "SELECT 1"}, (False, True, True)),
    ]
    for method, path, body, allowed in checks:
        for who, may in zip((viewer, editor, client), allowed, strict=True):
            status = who.request(method, path, json=body).status_code
            assert (status != 403) == may, (method, path, status, allowed)
    denied = viewer.get("/api/connections").json()["detail"]
    assert "Editor role" in denied and "you are Viewer" in denied


def test_editor_can_build_connections_using_only_connector_options(setup, monkeypatch):
    client, _, _, source, dest = setup
    editor = ready(client, "pipeline", "editor")
    assert editor.get(f"/api/sources/{source['id']}").status_code == 403
    assert editor.get(f"/api/destinations/{dest['id']}").status_code == 403
    assert editor.post(f"/api/sources/{source['id']}/test").status_code == 403
    options = editor.get("/api/connections/options").json()
    assert options == {
        "sources": [{"id": source["id"], "name": source["name"], "type": "postgres",
                     "typeTitle": "PostgreSQL", "schema": None}],
        "destinations": [{"id": dest["id"], "name": dest["name"], "type": "postgres",
                          "typeTitle": "PostgreSQL", "schema": dest["config"]["schema"]}],
    }

    def discover(self, config, secret, schema):
        if schema == "broken":
            raise OperationalError(None, None, RuntimeError(f"{config['host']} unavailable"))
        return {"schemas": ["public"], "schema": "public", "tables": []}

    monkeypatch.setattr(PostgresSource, "discover", discover)
    path = f"/api/connections/sources/{source['id']}/discover"
    assert editor.get(path).json()["schema"] == "public"
    failed = editor.get(path, params={"schema": "broken"})
    assert failed.status_code == 502 and source["config"]["host"] not in failed.text
    assert editor.get(f"/api/sources/{source['id']}/discover").status_code == 403

    body = {"name": "Editor connection", "sourceId": source["id"], "destinationId": dest["id"],
            "config": {"schema": "public", "tables": TABLES}}
    made = editor.post("/api/connections", json=body)
    assert made.status_code == 201
    connection_id = made.json()["id"]
    assert editor.put(f"/api/connections/{connection_id}",
                      json={**body, "name": "Renamed"}).status_code == 200
    assert editor.post(f"/api/connections/{connection_id}/runs", json={}).status_code == 201


def test_viewer_sees_tile_values_without_authoring_sql(app_parts, monkeypatch):
    client, _, _ = app_parts
    viewer = ready(client, "reports", "viewer")
    client.app.state.settings = Settings.from_env({
        "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://",
        "RUNTIME_LAKEHOUSE_CATALOG_URL": "http://lakekeeper:8181",
        "RUNTIME_LAKEHOUSE_S3_ENDPOINT": "http://seaweedfs:8333",
        "RUNTIME_LAKEHOUSE_S3_ACCESS_KEY": "key", "RUNTIME_LAKEHOUSE_S3_SECRET_KEY": "secret",
        "RUNTIME_LAKEHOUSE_TRINO_URL": "http://trino:8080",
    })
    dash = client.post("/api/dashboards", json={"name": "Orders"}).json()
    dash_path = f"/api/dashboards/{dash['id']}"
    body = {"source": {"mode": "sql", "sql": "SELECT * FROM orders"},
            "viz": {"type": "table"}}
    tile_id = client.post(f"{dash_path}/tiles", json=body).json()["id"]
    tile_path = f"{dash_path}/tiles/{tile_id}"
    assert viewer.get(dash_path).json()["tiles"][0]["source"] == {"mode": "sql"}
    assert client.get(dash_path).json()["tiles"][0]["source"]["sql"] == body["source"]["sql"]
    assert viewer.put(tile_path, json=body).status_code == 403
    assert viewer.delete(tile_path).status_code == 403
    assert viewer.put(f"{dash_path}/order", json={"tiles": [{"id": tile_id}]}).status_code == 403
    assert viewer.delete(dash_path).status_code == 403

    monkeypatch.setattr(charts, "data",
                        lambda *args: {"rows": [[17]], "sql": body["source"]["sql"]})
    assert viewer.get(f"{tile_path}/data").json() == {"rows": [[17]]}
    assert client.get(f"{tile_path}/data").json()["sql"] == body["source"]["sql"]

    def fail(*args):
        raise engine.QueryError("Table orders not found", 1, 15)

    monkeypatch.setattr(charts, "data", fail)
    failed = viewer.get(f"{tile_path}/data")
    assert failed.status_code == 400 and "orders" not in failed.json()["detail"]


def test_role_changes_sign_people_out_and_an_admin_always_remains(app_parts):
    client, db, _ = app_parts
    editor = ready(client, "ed", "editor")
    users = {u["username"]: u for u in client.get("/api/users").json()}
    assert set(users) == {"admin", "ed"}
    ed, admin = users["ed"]["id"], users["admin"]["id"]

    assert client.put(f"/api/users/{ed}", json={"role": "viewer"}).json()["role"] == "viewer"
    assert editor.get("/api/auth/me").status_code == 401  # signed out by the change

    # The only admin cannot be demoted or deleted, nor delete or reset themselves.
    assert client.put(f"/api/users/{admin}", json={"role": "editor"}).status_code == 409
    assert client.delete(f"/api/users/{admin}").status_code == 409
    assert client.post(f"/api/users/{admin}/reset-password").status_code == 409
    reset = client.post(f"/api/users/{ed}/reset-password").json()
    assert reset["user"]["mustChangePassword"] and reset["temporaryPassword"]
    sign_in(client, "ed", reset["temporaryPassword"])

    # With a second admin, the first may step down.
    client.put(f"/api/users/{ed}", json={"role": "admin"})
    assert client.put(f"/api/users/{admin}", json={"role": "editor"}).status_code == 200
    with db.session() as session:
        assert session.get(User, admin).role == "editor"
    # Changing your own role signs you out too; the next sign-in gets the new role.
    assert client.get("/api/users").status_code == 401


def test_existing_admins_keep_their_rights_after_the_upgrade(tmp_path):
    db = Database(f"sqlite:///{tmp_path / 'old.db'}")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0008")
        now = "2026-01-01 00:00:00"
        connection.execute(text(
            "INSERT INTO users (username, password_hash, is_admin, created_at, "
            f"password_changed_at) VALUES ('boss', 'x', 1, '{now}', '{now}'), "
            f"('staff', 'x', 0, '{now}', '{now}')"))
    db.migrate()
    with db.session() as session:
        roles = {u.username: (u.role, u.must_change_password) for u in session.query(User)}
    assert roles == {"boss": ("admin", False), "staff": ("viewer", False)}
