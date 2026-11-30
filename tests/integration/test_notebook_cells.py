"""End-to-end: notebook SQL and Python cells on the real stack (Kernel Gateway, Trino).

Run with: uv run pytest -m integration -k notebook_cells
"""

import threading
import time

import httpx
import pytest
from stack import Stack

pytestmark = pytest.mark.integration
HEADERS = {"X-PipeCrate-Client": "integration-test"}


@pytest.fixture
def stack(tmp_path):
    stack = Stack(tmp_path)
    stack.up()
    yield stack
    stack.destroy()


def signed_in(stack: Stack) -> httpx.Client:
    client = httpx.Client(base_url=stack.url, headers=HEADERS, timeout=120)
    assert client.post("/api/auth/login", json={
        "username": "admin", "password": stack.env["PIPECRATE_ADMIN_PASSWORD"]}).status_code == 200
    return client


def items(output: dict, kind: str) -> list[dict]:
    return [i for i in output["items"] if i["type"] == kind]


def test_sql_and_python_cells(stack):
    stack.compose("exec", "-T", "trino", "trino", "--user", "pipecrate", "--execute",
                  "CREATE SCHEMA lakehouse.demo; CREATE TABLE lakehouse.demo.sales AS "
                  "SELECT * FROM (VALUES (1, 'HCM', DECIMAL '10.50', DATE '2026-11-01'), "
                  "(2, 'HN', DECIMAL '4.00', DATE '2026-11-02'), "
                  "(3, 'HCM', DECIMAL '7.25', DATE '2026-11-03')) AS t(id, city, total, day)")
    client = signed_in(stack)
    nb = client.post("/api/notebooks", json={}).json()
    assert nb["python"] == {"available": True, "state": "off"}
    run = f"/api/notebooks/{nb['id']}/run"

    def python(code: str) -> dict:
        response = client.post(run, json={"type": "python", "source": code})
        assert response.status_code == 200, response.text
        return response.json()

    sql_cell = client.post(run, json={"type": "sql", "schema": "demo",
                                      "source": "SELECT city, sum(total) AS total FROM sales "
                                                "GROUP BY city ORDER BY city"}).json()
    assert sql_cell["status"] == "ok"
    assert items(sql_cell, "table")[0]["rows"] == [["HCM", "17.75"], ["HN", "4.00"]]

    first = python('df = sql("SELECT * FROM sales ORDER BY id", schema="demo")\n'
                   "print(len(df), df['total'].sum(), df['day'].dt.day.tolist())\ndf")
    assert first["status"] == "ok" and first["session"] == "new", first
    assert items(first, "stream")[0]["text"] == "3 21.75 [1, 2, 3]\n"
    [table] = items(first, "table")
    assert [c["name"] for c in table["columns"]] == ["id", "city", "total", "day"]
    assert table["rowCount"] == 3 and table["rows"][0][:3] == [1, "HCM", 10.5]

    # Variables stay between cells; plots come back as images.
    again = python("import matplotlib.pyplot as plt\n"
                   "df.groupby('city')['total'].sum().plot.bar()\nplt.show()\nlen(df)")
    assert again["session"] == "same"
    assert items(again, "image")[0]["mime"] == "image/png"
    assert items(again, "text")[-1]["text"] == "3"

    # sql() is read-only, and Python cannot reach the lakehouse services directly.
    denied = python('sql("DROP TABLE demo.sales")')
    assert denied["status"] == "error" and "read-only" in items(denied, "error")[0]["evalue"]
    for host, port in (("trino", 8080), ("postgres", 5432), ("seaweedfs", 8333)):
        blocked = python(f"import socket\nsocket.create_connection(({host!r}, {port}), 3)")
        assert blocked["status"] == "error", (host, blocked)

    # A long cell can be interrupted.
    result = {}
    worker = threading.Thread(target=lambda: result.update(python("import time\n"
                                                                  "time.sleep(120)")))
    worker.start()
    deadline = time.monotonic() + 30
    while client.get(f"/api/notebooks/{nb['id']}/python").json()["state"] != "busy":
        assert time.monotonic() < deadline
        time.sleep(0.2)
    client.post(f"/api/notebooks/{nb['id']}/python/interrupt")
    worker.join(30)
    assert items(result, "error")[0]["ename"] == "KeyboardInterrupt"

    # Restart clears the variables.
    client.post(f"/api/notebooks/{nb['id']}/python/restart")
    fresh = python("df")
    assert fresh["session"] == "new" and items(fresh, "error")[0]["ename"] == "NameError"

    # After the app restarts, old kernels are stopped and new ones get working tokens.
    stack.compose("restart", "pipecrate")
    stack.compose("up", "-d", "--wait", "pipecrate")
    client = signed_in(stack)
    after = python('len(sql("SELECT 1 AS x"))')
    assert after["session"] == "new" and items(after, "text")[0]["text"] == "1"
