"""The shipped postgres module: implicit provisioning, per-consumer databases, strict config."""

import shutil

import pytest
import yaml

from pipecrate.errors import IssueCode
from pipecrate.generator import COMPOSE_FILE, render_project
from pipecrate.registry import Registry
from pipecrate.resolver import resolve
from pipecrate.validator import validate

from conftest import REPO_ROOT, module, project, write_registry


@pytest.fixture
def registry_with_consumer(tmp_path):
    """Shipped postgres plus a fake module that needs metadata.db."""
    root = tmp_path / "modules"
    shutil.copytree(REPO_ROOT / "modules" / "postgres", root / "postgres")
    write_registry(root, [module("iceberg-catalog", provides=["iceberg.catalog"],
                                 deps=[{"capability": "metadata.db"}])])
    return Registry.load(root)


def compose_of(resolution) -> dict:
    return yaml.safe_load(render_project(resolution)[COMPOSE_FILE].content)


def test_added_implicitly_with_a_database_per_consumer(registry_with_consumer):
    result = resolve(project("iceberg-catalog"), registry_with_consumer)
    assert not result.issues
    assert [(m.id, m.reason) for m in result.implicit()] == [
        ("postgres", "required by iceberg-catalog for metadata.db")]

    compose = compose_of(result)
    script = compose["services"]["postgres"]["command"][0]
    assert "for db in iceberg_catalog; do" in script
    assert compose["services"]["iceberg-catalog"]["depends_on"] == {
        "postgres": {"condition": "service_healthy"}}


def test_configured_and_consumer_databases_are_merged(registry_with_consumer):
    spec = project("iceberg-catalog", postgres={"databases": ["zeta", "iceberg_catalog", "app"]})
    script = compose_of(resolve(spec, registry_with_consumer))["services"]["postgres"]["command"][0]
    assert "for db in app iceberg_catalog zeta; do" in script


def test_without_databases_no_create_loop(shipped_registry):
    compose = compose_of(resolve(project("postgres"), shipped_registry))
    service = compose["services"]["postgres"]
    assert "CREATE DATABASE" not in service["command"][0]
    assert "databases ready: (none)" in service["command"][0]
    assert service["ports"] == ["127.0.0.1:5432:5432"]
    assert service["volumes"] == ["postgres-data:/var/lib/postgresql"]


def test_password_is_referenced_not_embedded(shipped_registry):
    files = render_project(resolve(project("postgres"), shipped_registry))
    assert "POSTGRES_ADMIN_PASSWORD=__GENERATE__" in files[".env.example"].content
    assert "${POSTGRES_ADMIN_PASSWORD:?" in files[COMPOSE_FILE].content


@pytest.mark.parametrize("config", [
    {"databases": ["Sales"]},
    {"databases": ["x; DROP DATABASE postgres"]},
    {"databases": ["$(id)"]},
    {"databases": ["template1"]},
    {"adminUser": "postgres"},
    {"adminUser": "admin'--"},
    {"image": "postgres:latest"},
])
def test_unsafe_config_is_rejected(shipped_registry, config):
    report = validate(project("postgres", postgres=config), shipped_registry)
    assert IssueCode.INVALID_CONFIG in {i.code for i in report.issues}
