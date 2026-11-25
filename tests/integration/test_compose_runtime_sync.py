"""End-to-end data movement: PostgreSQL and MySQL sources into the platform PostgreSQL.

Run with: uv run pytest -m integration -k sync
(needs Docker and network access; pulls mysql:8.4 for the MySQL source)
"""

import socket
import subprocess
import time
import uuid

import httpx
import pytest
import yaml

from pipecrate.service import ProjectService

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}
MYSQL_OVERRIDE = """services:
  mysql:
    image: mysql:8.4
    environment:
      MYSQL_ROOT_PASSWORD: root-pass-123
      MYSQL_DATABASE: shop
      MYSQL_USER: reader
      MYSQL_PASSWORD: reader-pass-123
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "127.0.0.1", "-uroot", "-proot-pass-123"]
      interval: 3s
      timeout: 5s
      retries: 60
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env_values(project_dir) -> dict[str, str]:
    lines = (project_dir / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


@pytest.fixture
def stack(tmp_path, shipped_registry):
    service = ProjectService(shipped_registry)
    app_port, pg_port = free_port(), free_port()
    service.init(tmp_path, f"pc-it-{uuid.uuid4().hex[:8]}", ["pipecrate-runtime"])
    spec_file = tmp_path / "pipecrate.yaml"
    spec = yaml.safe_load(spec_file.read_text())
    spec["spec"]["modules"]["pipecrate-runtime"]["config"] = {"ports": {"app": app_port}}
    spec["spec"]["modules"]["postgres"] = {"enabled": True, "config": {
        "ports": {"postgres": pg_port}, "databases": ["analytics", "shop"]}}
    spec_file.write_text(yaml.safe_dump(spec))
    service.generate(tmp_path)
    (tmp_path / "deploy/compose/compose.override.yaml").write_text(MYSQL_OVERRIDE)
    adapter = service.runtime(tmp_path)
    service.up(tmp_path)
    yield tmp_path, adapter, f"http://127.0.0.1:{app_port}"
    subprocess.run(adapter.base_command() + ["down", "--volumes", "--rmi", "local"],
                   cwd=tmp_path, capture_output=True)


def sql(adapter, project_dir, service: str, statement: str, db: str) -> str:
    env = env_values(project_dir)
    if service == "postgres":
        argv = ["exec", "-T", "-e", f"PGPASSWORD={env['POSTGRES_ADMIN_PASSWORD']}", "postgres",
                "psql", "-h", "127.0.0.1", "-U", "pipecrate", "-d", db, "-v", "ON_ERROR_STOP=1",
                "-tAc", statement]
    else:
        argv = ["exec", "-T", "mysql", "mysql", "-uroot", "-proot-pass-123", db, "-e", statement]
    result = subprocess.run(adapter.base_command() + argv, cwd=project_dir, capture_output=True,
                            text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def wait_for(client: httpx.Client, run_id: int, timeout: float = 180) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(1)
    raise AssertionError(f"run {run_id} did not finish: {run}")


def run_once(client, connection_id: int, full_reload: bool = False) -> dict:
    started = client.post(f"/api/connections/{connection_id}/runs",
                          json={"fullReload": full_reload})
    assert started.status_code == 201, started.text
    return wait_for(client, started.json()["id"])


def test_sync_postgres_and_mysql_into_the_warehouse(stack):
    project_dir, adapter, base = stack
    env = env_values(project_dir)
    sql(adapter, project_dir, "postgres", """
        CREATE TABLE customers (id int PRIMARY KEY, name text,
                                updated_at timestamptz NOT NULL DEFAULT now());
        INSERT INTO customers VALUES (1, 'An', now() - interval '2 days'),
                                     (2, 'Binh', now() - interval '1 day');
        CREATE TABLE events (id serial, kind text);
        INSERT INTO events (kind) VALUES ('view'), ('cart'), ('buy');""", "shop")
    sql(adapter, project_dir, "mysql", """
        CREATE TABLE orders (id INT PRIMARY KEY, total DECIMAL(12,2),
                             updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO orders (id, total) VALUES (1, 150000.50), (2, 99000);""", "shop")

    client = httpx.Client(base_url=base, headers=HEADERS, timeout=30)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    warehouse = client.post("/api/destinations", json={
        "name": "Warehouse", "type": "postgres",
        "config": {"platform": True, "database": "analytics"}}).json()
    assert warehouse["test"]["ok"], warehouse

    # PostgreSQL source: discover, accept the suggestions, run.
    shop = client.post("/api/sources", json={
        "name": "Shop", "type": "postgres",
        "config": {"host": "postgres", "port": 5432, "database": "shop", "username": "pipecrate",
                   "sslmode": "disable"},
        "secret": {"password": env["POSTGRES_ADMIN_PASSWORD"]}}).json()
    assert shop["test"]["ok"], shop
    found = client.get(f"/api/sources/{shop['id']}/discover").json()
    suggestions = {t["name"]: (t["suggestedMode"], t["suggestedCursor"]) for t in found["tables"]}
    assert suggestions == {"customers": ("merge", "updated_at"), "events": ("full", None)}
    connection = client.post("/api/connections", json={
        "name": "Shop to warehouse", "sourceId": shop["id"], "destinationId": warehouse["id"],
        "config": {"schema": "public", "tablePrefix": "shop_", "tables": [
            {"name": n, "mode": m, "cursor": c} for n, (m, c) in suggestions.items()]}}).json()

    first = run_once(client, connection["id"])
    assert first["status"] == "succeeded", first
    assert first["tables"] == {"shop_customers": 2, "shop_events": 3}
    assert "Loaded 5 rows" in first["log"] and env["POSTGRES_ADMIN_PASSWORD"] not in first["log"]
    assert sql(adapter, project_dir, "postgres",
               "SELECT count(*) FROM raw.shop_customers", "analytics") == "2"

    # Incremental: only the changed and the new customer are read; merge keeps one row each.
    sql(adapter, project_dir, "postgres", """
        UPDATE customers SET name = 'Binh 2', updated_at = now() WHERE id = 2;
        INSERT INTO customers VALUES (3, 'Chi', now());""", "shop")
    second = run_once(client, connection["id"])
    assert second["status"] == "succeeded", second
    assert second["tables"]["shop_customers"] == 2 and second["tables"]["shop_events"] == 3
    assert sql(adapter, project_dir, "postgres",
               "SELECT string_agg(name, ',' ORDER BY id) FROM raw.shop_customers",
               "analytics") == "An,Binh 2,Chi"

    reload = run_once(client, connection["id"], full_reload=True)
    assert reload["status"] == "succeeded" and reload["fullReload"] is True
    assert reload["tables"]["shop_customers"] == 3

    # MySQL source over TLS.
    legacy = client.post("/api/sources", json={
        "name": "Legacy orders", "type": "mysql",
        "config": {"host": "mysql", "port": 3306, "database": "shop", "username": "reader",
                   "sslmode": "require"},
        "secret": {"password": "reader-pass-123"}}).json()
    assert legacy["test"]["ok"], legacy
    tables = client.get(f"/api/sources/{legacy['id']}/discover").json()["tables"]
    assert [(t["name"], t["suggestedMode"]) for t in tables] == [("orders", "merge")]
    orders = client.post("/api/connections", json={
        "name": "Legacy to warehouse", "sourceId": legacy["id"],
        "destinationId": warehouse["id"],
        "config": {"schema": "shop", "tablePrefix": "legacy_", "tables": [
            {"name": "orders", "mode": "merge", "cursor": "updated_at"}]}}).json()
    mysql_run = run_once(client, orders["id"])
    assert mysql_run["status"] == "succeeded", mysql_run
    assert sql(adapter, project_dir, "postgres",
               "SELECT sum(total)::text FROM raw.legacy_orders", "analytics") == "249000.50"
    # The two connections share schema raw without touching each other's tables.
    assert sql(adapter, project_dir, "postgres",
               "SELECT count(*) FROM raw.shop_customers", "analytics") == "3"

    # A broken table selection fails clearly, with the log kept.
    broken = client.post("/api/connections", json={
        "name": "Broken", "sourceId": shop["id"], "destinationId": warehouse["id"],
        "config": {"schema": "public", "tables": [{"name": "no_such_table", "mode": "full"}]}})
    failed = run_once(client, broken.json()["id"])
    assert failed["status"] == "failed" and failed["error"]
    assert "no_such_table" in failed["error"] + failed["log"]
    history = client.get(f"/api/runs?connection={connection['id']}").json()
    assert [r["status"] for r in history] == ["succeeded"] * 3
