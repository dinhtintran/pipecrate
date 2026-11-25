"""End-to-end: generate a Trino project, start it with Compose, query it, stop it.

Run with: uv run pytest -m integration   (needs Docker; pulls trinodb/trino:484)
"""

import socket
import subprocess
import uuid

import pytest

from pipecrate.registry import Registry
from pipecrate.service import ProjectService

pytestmark = pytest.mark.integration


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def trino_project(tmp_path, shipped_registry: Registry):
    service = ProjectService(shipped_registry)
    name = f"pc-it-{uuid.uuid4().hex[:8]}"
    service.init(tmp_path, name, ["trino"])
    spec = tmp_path / "pipecrate.yaml"
    spec.write_text(spec.read_text().replace(
        "      enabled: true\n", f"      enabled: true\n      config:\n        ports:\n"
                                 f"          http: {free_port()}\n", 1))
    service.generate(tmp_path)
    adapter = service.runtime(tmp_path)
    yield tmp_path, adapter
    adapter.down(remove_volumes=True)


def test_trino_up_status_query_down(trino_project):
    project_dir, adapter = trino_project
    adapter.validate()
    adapter.up(["trino"])

    status = {s.service: s for s in adapter.status()}
    assert status["trino"].state == "running" and status["trino"].health == "healthy"

    query = adapter.base_command() + ["exec", "-T", "trino", "trino", "--output-format", "TSV",
                                      "--execute", "SELECT count(*) FROM tpch.tiny.nation"]
    result = subprocess.run(query, cwd=project_dir, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "25"

    assert "SERVER STARTED" in adapter.logs("trino", tail=2000)

    # The generated scripts work without PipeCrate as well.
    scripted = subprocess.run(["./scripts/status.sh"], cwd=project_dir, capture_output=True,
                              text=True, check=True)
    assert "trino" in scripted.stdout

    adapter.down()
    assert {s.state for s in adapter.status()} == {"not-created"}
