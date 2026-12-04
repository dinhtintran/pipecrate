"""The paged run history: newest first, filters, totals and status counts."""

from __future__ import annotations

from test_transformation_runs import add_run, add_transformation

from pipecrate.db import Run

from app_helpers import app_parts, new_connection, setup  # noqa: F401 - fixtures


def test_run_history_pages_filters_and_counts(setup):
    client, db, _, source, dest = setup
    connection = new_connection(client, source, dest).json()["id"]
    transformation = add_transformation(db, name="shop_daily", table="shop_daily")
    with db.session() as session:
        for n in range(30):
            session.add(Run(connection_id=connection, trigger="manual",
                            status="failed" if n % 10 == 0 else "succeeded",
                            error="disk 100% full" if n % 10 == 0 else None))
    add_run(db, transformation, status="queued")
    add_run(db, transformation, status="running")

    first = client.get("/api/runs/page?limit=10").json()
    assert first["total"] == 32 and len(first["runs"]) == 10
    assert first["statusCounts"] == {"running": 2, "succeeded": 27, "skipped": 0,
                                     "failed": 3, "cancelled": 0}
    ids = [r["id"] for r in first["runs"]]
    assert ids == sorted(ids, reverse=True)
    last = client.get("/api/runs/page?limit=10&offset=30").json()
    assert len(last["runs"]) == 2 and last["runs"][-1]["id"] == 1

    failed = client.get("/api/runs/page?status=failed").json()
    assert failed["total"] == 3 and {r["status"] for r in failed["runs"]} == {"failed"}
    assert failed["statusCounts"]["succeeded"] == 27  # counts ignore the status filter
    running = client.get("/api/runs/page?status=running").json()
    assert {r["status"] for r in running["runs"]} == {"queued", "running"}

    assert client.get("/api/runs/page?kind=transformation").json()["total"] == 2
    assert client.get(f"/api/runs/page?connection={connection}").json()["total"] == 30
    assert client.get("/api/runs/page?trigger=schedule").json()["total"] == 2
    # Search: the owner's name (with "_" taken literally), the error, or the run number.
    assert client.get("/api/runs/page?q=shop_d").json()["total"] == 2
    assert client.get("/api/runs/page?q=shopXdaily").json()["total"] == 0
    assert client.get("/api/runs/page?q=100%25").json()["total"] == 3
    assert [r["id"] for r in client.get("/api/runs/page?q=%235").json()["runs"]] == [5]
    assert client.get("/api/runs/page?limit=500").status_code == 422
    assert client.get("/api/runs/page?status=queued").status_code == 422
