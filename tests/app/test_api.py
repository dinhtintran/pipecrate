"""The app: settings, passwords, credential vault, migrations, sign-in and sessions."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from pipecrate import auth
from pipecrate.app import COOKIE, create_app
from pipecrate.db import AuthSession, Database, User, utcnow
from pipecrate.security import Vault, hash_password, password_problem, verify_password
from pipecrate.settings import Settings, SettingsError

ADMIN_PASSWORD = "correct-horse-battery"
HEADERS = {"X-PipeCrate-Client": "test"}


def settings_for(tmp_path, **overrides) -> Settings:
    env = {"RUNTIME_DATABASE_URL": f"sqlite:///{tmp_path / 'runtime.db'}",
           "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_ADMIN_PASSWORD": ADMIN_PASSWORD}
    env.update(overrides)
    return Settings.from_env(env)


@pytest.fixture
def runtime(tmp_path):
    settings = settings_for(tmp_path)
    database = Database(settings.database_url)
    database.migrate()
    with database.session() as session:
        auth.ensure_admin(session, settings)
    return settings, database


@pytest.fixture
def client(runtime):
    settings, database = runtime
    return TestClient(create_app(settings, database))


def login(client: TestClient, password: str = ADMIN_PASSWORD):
    return client.post("/api/auth/login", headers=HEADERS,
                       json={"username": "admin", "password": password})


# -- settings and security primitives -------------------------------------------------

def test_settings_require_a_strong_secret_and_db_parts():
    with pytest.raises(SettingsError, match="RUNTIME_SECRET_KEY is not set"):
        Settings.from_env({})
    with pytest.raises(SettingsError, match="at least 16"):
        Settings.from_env({"RUNTIME_SECRET_KEY": "short"})
    with pytest.raises(SettingsError, match="RUNTIME_DB_USER"):
        Settings.from_env({"RUNTIME_SECRET_KEY": "s" * 32})
    with pytest.raises(SettingsError, match="RUNTIME_ADMIN_USER"):
        Settings.from_env({"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_ADMIN_USER": "Bad User"})


def test_timezone_and_public_url_settings():
    base = {"RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DATABASE_URL": "sqlite://"}
    default = Settings.from_env(base)
    assert (default.timezone, default.public_url) == ("Asia/Ho_Chi_Minh", "")
    custom = Settings.from_env({**base, "RUNTIME_TIMEZONE": "Europe/Berlin",
                                "RUNTIME_PUBLIC_URL": "https://data.example.com/"})
    assert (custom.tz.key, custom.public_url) == ("Europe/Berlin", "https://data.example.com")
    for name, value in [("RUNTIME_TIMEZONE", "Mars/Base"), ("RUNTIME_TIMEZONE", "../etc"),
                        ("RUNTIME_PUBLIC_URL", "data.example.com"),
                        ("RUNTIME_PUBLIC_URL", "https://x.example/?a=1")]:
        with pytest.raises(SettingsError, match=name):
            Settings.from_env({**base, name: value})


def test_postgres_url_is_built_from_parts_without_escaping_problems():
    settings = Settings.from_env({
        "RUNTIME_SECRET_KEY": "s" * 32, "RUNTIME_DB_USER": "pipecrate",
        "RUNTIME_DB_PASSWORD": "p@ss/w:rd", "RUNTIME_DB_NAME": "pipecrate"})
    url = settings.database_url
    assert (url.host, url.port, url.password, url.database) == (
        "postgres", 5432, "p@ss/w:rd", "pipecrate")


def test_password_hashing():
    stored = hash_password("a long enough password")
    assert stored.startswith("scrypt$") and "a long enough" not in stored
    assert verify_password("a long enough password", stored)
    assert not verify_password("wrong password!!", stored)
    assert not verify_password("anything", "not-a-hash")
    assert hash_password("same password!!") != hash_password("same password!!")  # salted
    assert password_problem("short") and password_problem(" padded password ")
    assert password_problem("twelve chars") is None


def test_vault_round_trip_and_wrong_key():
    vault = Vault("k" * 32)
    token = vault.encrypt({"password": "db-secret", "port": 5432})
    assert "db-secret" not in token
    assert vault.decrypt(token) == {"password": "db-secret", "port": 5432}
    with pytest.raises(ValueError, match="RUNTIME_SECRET_KEY changed"):
        Vault("x" * 32).decrypt(token)


# -- database bootstrap ---------------------------------------------------------------

def test_migrations_create_tables_and_are_idempotent(runtime):
    _, database = runtime
    database.migrate()
    tables = set(inspect(database.engine).get_table_names())
    assert {"users", "sessions", "alembic_version"} <= tables


def test_admin_is_created_once_from_the_environment(tmp_path, runtime):
    settings, database = runtime
    with database.session() as session:
        admin = session.scalar(select(User))
        assert (admin.username, admin.is_admin) == ("admin", True)
        assert ADMIN_PASSWORD not in admin.password_hash
        # A second start (even with a new env password) changes nothing.
        changed = settings_for(tmp_path, RUNTIME_ADMIN_PASSWORD="another-password-1")
        assert auth.ensure_admin(session, changed) is False


def test_weak_or_missing_admin_password(tmp_path):
    settings = settings_for(tmp_path, RUNTIME_ADMIN_PASSWORD="weak")
    database = Database(settings.database_url)
    database.migrate()
    with pytest.raises(auth.AuthError, match="not acceptable"), database.session() as session:
        auth.ensure_admin(session, settings)
    with database.session() as session:
        assert auth.ensure_admin(session, settings_for(tmp_path, RUNTIME_ADMIN_PASSWORD="")) \
            is False


# -- HTTP API -------------------------------------------------------------------------

def test_health_is_public(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["database"] is True


def test_login_sets_a_strict_http_only_cookie(client):
    response = login(client)
    assert response.status_code == 200
    assert response.json()["username"] == "admin"
    cookie = response.headers["set-cookie"]
    assert f"{COOKIE}=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert client.get("/api/auth/me").json()["username"] == "admin"


def test_session_token_is_stored_hashed(client, runtime):
    login(client)
    token = client.cookies[COOKIE]
    with runtime[1].session() as session:
        stored = session.scalars(select(AuthSession.id)).all()
    assert len(stored) == 1 and stored[0] != token


def test_wrong_password_and_unknown_user_look_the_same(client):
    wrong = login(client, "wrong-password-123")
    unknown = client.post("/api/auth/login", headers=HEADERS,
                          json={"username": "nobody", "password": "whatever-123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_protected_routes_need_a_session(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/password", headers=HEADERS,
                       json={"current": "a", "new": "b"}).status_code == 401


def test_mutations_need_the_client_header(client):
    response = client.post("/api/auth/login", json={"username": "admin",
                                                     "password": ADMIN_PASSWORD})
    assert response.status_code == 403
    assert COOKIE not in response.headers.get("set-cookie", "")


def test_logout_revokes_the_session(client):
    login(client)
    token = client.cookies[COOKIE]
    assert client.post("/api/auth/logout", headers=HEADERS).status_code == 204
    client.cookies.set(COOKIE, token)  # replaying the old cookie does not work
    assert client.get("/api/auth/me").status_code == 401


def test_expired_sessions_are_rejected(client, runtime):
    login(client)
    with runtime[1].session() as session:
        for row in session.scalars(select(AuthSession)):
            row.expires_at = utcnow() - timedelta(seconds=1)
    assert client.get("/api/auth/me").status_code == 401


def test_change_password_signs_out_other_sessions(runtime):
    settings, database = runtime
    first, second = (TestClient(create_app(settings, database)) for _ in range(2))
    login(first)
    login(second)
    weak = first.post("/api/auth/password", headers=HEADERS,
                      json={"current": ADMIN_PASSWORD, "new": "short"})
    assert weak.status_code == 400
    wrong = first.post("/api/auth/password", headers=HEADERS,
                       json={"current": "not-it-at-all", "new": "a-new-password-1"})
    assert wrong.status_code == 400 and "incorrect" in wrong.json()["detail"]
    ok = first.post("/api/auth/password", headers=HEADERS,
                    json={"current": ADMIN_PASSWORD, "new": "a-new-password-1"})
    assert ok.status_code == 200
    assert first.get("/api/auth/me").status_code == 200
    assert second.get("/api/auth/me").status_code == 401
    assert login(second, "a-new-password-1").status_code == 200


def test_repeated_failures_are_throttled(runtime):
    settings, database = runtime
    now = [0.0]
    throttle = auth.LoginThrottle(per_user=3, per_client=10, window=60, clock=lambda: now[0])
    client = TestClient(create_app(settings, database, throttle))
    for _ in range(3):
        assert login(client, "wrong-password-123").status_code == 401
    blocked = login(client)  # even the right password waits
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    now[0] = 61
    assert login(client).status_code == 200


def test_reset_password_signs_out_everywhere(client, runtime):
    login(client)
    with runtime[1].session() as session:
        auth.reset_password(session, "admin", "recovered-password")
    assert client.get("/api/auth/me").status_code == 401
    assert login(client, "recovered-password").status_code == 200
    with pytest.raises(auth.AuthError), runtime[1].session() as session:
        auth.reset_password(session, "ghost", "recovered-password")


def test_security_headers_and_unknown_api_routes(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"


def test_ui_fallback_and_path_traversal(tmp_path, runtime):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<div id=root></div>")
    (web / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("top secret")
    settings = settings_for(tmp_path, RUNTIME_WEB_DIR=str(web))
    client = TestClient(create_app(settings, runtime[1]))
    assert client.get("/connections/42").text == "<div id=root></div>"
    assert client.get("/docs/sources/source-postgres").text == "<div id=root></div>"
    missing = client.get("/api/no-such-thing")
    assert missing.status_code == 404 and missing.json() == {"detail": "Not found."}
    asset = client.get("/assets/app.js")
    assert asset.text == "console.log(1)" and "immutable" in asset.headers["Cache-Control"]
    assert "top secret" not in client.get("/../secret.txt").text
    assert "top secret" not in client.get("/%2e%2e/secret.txt").text
