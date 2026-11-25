import os
from pathlib import Path

import pytest
import yaml

from pipecrate.errors import GenerationError
from pipecrate.generator import COMPOSE_FILE, render_project
from pipecrate.models.module import Ownership
from pipecrate.resolver import resolve

from conftest import REPO_ROOT, module, project

GOLDEN = REPO_ROOT / "tests" / "golden" / "seaweedfs-trino"
FAKE_MINIO = {"image": "example.invalid/minio:RELEASE.test"}


def golden_spec():
    spec = project("trino", "seaweedfs", name="seaweedfs-trino")
    spec.metadata.description = "Golden-file fixture"
    return spec


def test_golden_files(shipped_registry):
    """Generated output is reviewed as plain files. Refresh with UPDATE_GOLDEN=1."""
    files = render_project(resolve(golden_spec(), shipped_registry))
    if os.environ.get("UPDATE_GOLDEN"):
        for path, file in files.items():
            target = GOLDEN / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(file.content)
    on_disk = sorted(str(p.relative_to(GOLDEN)) for p in GOLDEN.rglob("*") if p.is_file())
    assert on_disk == sorted(files), "file set changed; rerun with UPDATE_GOLDEN=1 and review"
    for path, file in files.items():
        assert (GOLDEN / path).read_text() == file.content, path


def test_rendering_is_deterministic(shipped_registry):
    first = render_project(resolve(golden_spec(), shipped_registry))
    second = render_project(resolve(golden_spec(), shipped_registry))
    assert first == second


def test_only_selected_services_are_generated(shipped_registry):
    files = render_project(resolve(project("trino"), shipped_registry))
    compose = yaml.safe_load(files[COMPOSE_FILE].content)
    assert list(compose["services"]) == ["trino"]
    assert "volumes" not in compose
    assert not any("minio" in path for path in files)


def test_ports_bind_to_loopback_and_services_are_labelled(shipped_registry):
    compose = yaml.safe_load(render_project(resolve(golden_spec(), shipped_registry))
                             [COMPOSE_FILE].content)
    for service in compose["services"].values():
        assert all(port.startswith("127.0.0.1:") for port in service["ports"])
        assert service["labels"]["io.pipecrate.module"] in {"trino", "seaweedfs"}
    assert compose["name"] == "seaweedfs-trino"


@pytest.mark.parametrize("spec", [
    golden_spec(), project("minio", minio=FAKE_MINIO)], ids=["seaweedfs", "minio"])
def test_secrets_are_referenced_not_embedded(shipped_registry, spec):
    files = render_project(resolve(spec, shipped_registry))
    env_example = files[".env.example"].content
    secret = "SEAWEEDFS_S3_SECRET_KEY" if "seaweedfs" in spec.spec.modules \
        else "MINIO_ROOT_PASSWORD"
    assert f"{secret}=__GENERATE__" in env_example
    assert "${" + secret + ":?" in files[COMPOSE_FILE].content


def test_ownership_and_permissions(shipped_registry):
    files = render_project(resolve(project("trino"), shipped_registry))
    assert files["README.md"].ownership is Ownership.SEED
    assert files[COMPOSE_FILE].ownership is Ownership.MANAGED
    assert files["scripts/up.sh"].executable and not files["scripts/lib.sh"].executable


def test_refuses_to_render_invalid_resolution(shipped_registry):
    with pytest.raises(GenerationError):
        render_project(resolve(project("trino", trino={"lakehouse": {"enabled": True}}),
                               shipped_registry))


def test_dependencies_become_depends_on(make_registry):
    registry = make_registry(module("db", provides=["db"], implicit=True),
                             module("app", deps=[{"capability": "db"}]))
    compose = yaml.safe_load(render_project(resolve(project("app"), registry))[COMPOSE_FILE]
                             .content)
    assert compose["services"]["app"]["depends_on"] == {"db": {"condition": "service_healthy"}}


def test_template_must_render_declared_services(make_registry, tmp_path):
    registry = make_registry(module("app"))
    Path(registry.get("app").root / "compose.yaml.j2").write_text(
        "services:\n  other:\n    image: x:1\n")
    with pytest.raises(GenerationError, match="declares"):
        render_project(resolve(project("app"), registry))


def test_logical_only_project_has_no_compose_file(make_registry):
    registry = make_registry(module("lib", kind="logical", targets=[]))
    assert COMPOSE_FILE not in render_project(resolve(project("lib"), registry))
