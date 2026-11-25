import json
import subprocess

import pytest

from pipecrate.adapters.compose import ComposeAdapter
from pipecrate.errors import RuntimeAdapterError
from pipecrate.planner import apply, plan
from pipecrate.resolver import resolve

from conftest import project

FAKE_MINIO = {"image": "example.invalid/minio:RELEASE.test"}


class FakeRunner:
    def __init__(self, stdout="", returncode=0, stderr=""):
        self.calls: list[list[str]] = []
        self.result = (stdout, returncode, stderr)

    def __call__(self, argv, cwd):
        self.calls.append(list(argv))
        stdout, code, stderr = self.result
        return subprocess.CompletedProcess(argv, code, stdout, stderr)


@pytest.fixture
def generated(tmp_path, shipped_registry):
    apply(plan(tmp_path, resolve(project("trino", "minio", name="demo", minio=FAKE_MINIO),
                                 shipped_registry)))
    return tmp_path


@pytest.fixture(autouse=True)
def docker_on_path(monkeypatch):
    monkeypatch.setattr("pipecrate.adapters.compose.shutil.which", lambda _: "/usr/bin/docker")


def adapter(path, runner):
    return ComposeAdapter.for_project(path, runner=runner)


def test_requires_generated_project(tmp_path):
    with pytest.raises(RuntimeAdapterError, match="not been generated"):
        ComposeAdapter.for_project(tmp_path)


def test_base_command_uses_project_name_and_env_file(generated):
    (generated / ".env").write_text("MINIO_ROOT_USER=admin\nMINIO_ROOT_PASSWORD=supersecret\n")
    runner = FakeRunner()
    adapter(generated, runner).validate()
    assert runner.calls[0] == [
        "docker", "compose", "--project-name", "demo", "--project-directory", "deploy/compose",
        "-f", "deploy/compose/compose.yaml", "--env-file", ".env", "config", "--quiet"]


def test_override_file_is_included_when_present(generated):
    (generated / "deploy/compose/compose.override.yaml").write_text("services: {}\n")
    runner = FakeRunner()
    adapter(generated, runner).validate()
    assert "deploy/compose/compose.override.yaml" in runner.calls[0]


def test_up_requires_env_when_secrets_exist(generated):
    with pytest.raises(RuntimeAdapterError, match="init-env.sh"):
        adapter(generated, FakeRunner()).up()


def test_status_without_env_reports_not_created_without_running_compose(generated):
    runner = FakeRunner()
    statuses = adapter(generated, runner).status()
    assert runner.calls == []
    assert statuses and {s.state for s in statuses} == {"not-created"}


def test_up_single_module_targets_only_its_services(generated):
    (generated / ".env").write_text("MINIO_ROOT_USER=a\n")
    runner = FakeRunner()
    adapter(generated, runner).up(["trino"])
    assert runner.calls[0][-4:] == ["up", "--detach", "--wait", "trino"]
    assert "--remove-orphans" not in runner.calls[0]


def test_unknown_module_rejected_before_running_anything(generated):
    runner = FakeRunner()
    with pytest.raises(RuntimeAdapterError, match="not part of this project"):
        adapter(generated, runner).logs("kafka; rm -rf /")
    assert runner.calls == []


def test_down_keeps_volumes_by_default(generated):
    runner = FakeRunner()
    a = adapter(generated, runner)
    a.down()
    a.down(remove_volumes=True)
    assert "--volumes" not in runner.calls[0] and "--volumes" in runner.calls[1]


def test_status_maps_services_to_modules(generated):
    (generated / ".env").write_text("MINIO_ROOT_USER=a\n")
    rows = [{"Service": "trino", "State": "running", "Health": "healthy", "ExitCode": 0,
             "Publishers": [{"URL": "127.0.0.1", "PublishedPort": 8080, "TargetPort": 8080}]}]
    runner = FakeRunner(stdout="\n".join(json.dumps(r) for r in rows))
    statuses = {s.service: s for s in adapter(generated, runner).status()}
    assert statuses["trino"].health == "healthy"
    assert statuses["trino"].ports == "127.0.0.1:8080->8080"
    assert statuses["minio"].state == "not-created"


def test_logs_and_errors_are_redacted(generated):
    (generated / ".env").write_text("MINIO_ROOT_PASSWORD=supersecret\n")
    out = adapter(generated, FakeRunner(stdout="login supersecret ok\n")).logs("minio")
    assert "supersecret" not in out and "******" in out
    failing = FakeRunner(returncode=1, stderr="bad password supersecret")
    with pytest.raises(RuntimeAdapterError) as exc:
        adapter(generated, failing).validate()
    assert "supersecret" not in str(exc.value)


def test_missing_docker_is_a_clear_error(generated, monkeypatch):
    monkeypatch.setattr("pipecrate.adapters.compose.shutil.which", lambda _: None)
    with pytest.raises(RuntimeAdapterError, match="docker CLI not found"):
        adapter(generated, FakeRunner()).validate()
