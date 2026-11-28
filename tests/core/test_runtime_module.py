"""The shipped pipecrate-runtime module and verbatim asset copying in the generator."""

import os

import pytest
import yaml

from pipecrate.errors import GenerationError, RegistryError
from pipecrate.generator import COMPOSE_FILE, render_project
from pipecrate.models.module import Ownership
from pipecrate.registry import Registry
from pipecrate.resolver import resolve
from pipecrate.validator import validate

from conftest import module, project, write_registry


@pytest.fixture(scope="module")
def files():
    return render_project(resolve(project("pipecrate-runtime"), Registry.load()))


def test_postgres_is_added_with_a_runtime_database(files):
    compose = yaml.safe_load(files[COMPOSE_FILE].content)
    assert "for db in pipecrate_runtime; do" in compose["services"]["postgres"]["command"][0]
    service = compose["services"]["pipecrate-runtime"]
    assert service["depends_on"] == {"postgres": {"condition": "service_healthy"}}
    env = service["environment"]
    assert (env["RUNTIME_DB_HOST"], env["RUNTIME_DB_NAME"], env["RUNTIME_DB_USER"]) == (
        "postgres", "pipecrate_runtime", "pipecrate")
    assert service["ports"] == ["127.0.0.1:8070:8000"]
    assert env["RUNTIME_PLATFORM_DATABASES"] == ""  # postgres config.databases is empty
    assert service["build"] == {"context": "../runtime"} and service["pull_policy"] == "build"


def test_platform_databases_come_from_postgres_config():
    spec = project("pipecrate-runtime", postgres={"databases": ["analytics", "mart"]})
    compose = yaml.safe_load(render_project(resolve(spec, Registry.load()))[COMPOSE_FILE].content)
    env = compose["services"]["pipecrate-runtime"]["environment"]
    assert env["RUNTIME_PLATFORM_DATABASES"] == "analytics,mart"
    assert "pipecrate_runtime" not in env["RUNTIME_PLATFORM_DATABASES"]


def test_secrets_are_referenced_not_embedded(files):
    env = yaml.safe_load(files[COMPOSE_FILE].content)["services"]["pipecrate-runtime"][
        "environment"]
    assert env["RUNTIME_SECRET_KEY"].startswith("${PIPECRATE_SECRET_KEY:?")
    assert env["RUNTIME_ADMIN_PASSWORD"].startswith("${PIPECRATE_ADMIN_PASSWORD:?")
    assert env["RUNTIME_DB_PASSWORD"].startswith("${POSTGRES_ADMIN_PASSWORD:?")
    example = files[".env.example"].content
    assert "PIPECRATE_SECRET_KEY=__GENERATE__" in example
    assert "PIPECRATE_ADMIN_PASSWORD=__GENERATE__" in example


def test_app_source_is_copied_without_build_output(files):
    copied = [p for p in files if p.startswith("deploy/runtime/")]
    assert "deploy/runtime/Dockerfile" in copied
    assert "deploy/runtime/web/package-lock.json" in copied
    assert "deploy/runtime/src/pipecrate_runtime/migrations/versions/0001_users_and_sessions.py" \
        in copied
    assert not [p for p in copied if "node_modules" in p or "/dist/" in p
                or "__pycache__" in p]
    assert all(files[p].ownership is Ownership.MANAGED and files[p].source ==
               "pipecrate-runtime" for p in copied)


@pytest.mark.parametrize("config", [{"adminUser": "Root!"}, {"timezone": "Not a zone!"},
                                    {"publicUrl": "ftp://x"},
                                    {"publicUrl": 'https://x.example/"; rm -rf'}])
def test_runtime_config_is_validated(config):
    spec = project("pipecrate-runtime", pipecrate_runtime=config)
    report = validate(spec, Registry.load())
    assert not report.ok
    assert any(i.code.value == "invalid_config" for i in report.issues)


def test_timezone_and_public_url_reach_the_app(files):
    env = yaml.safe_load(files[COMPOSE_FILE].content)["services"]["pipecrate-runtime"][
        "environment"]
    assert (env["RUNTIME_TIMEZONE"], env["RUNTIME_PUBLIC_URL"]) == ("Asia/Ho_Chi_Minh", "")
    spec = project("pipecrate-runtime", pipecrate_runtime={
        "timezone": "UTC", "publicUrl": "https://data.example.com"})
    assert validate(spec, Registry.load()).ok
    compose = yaml.safe_load(render_project(resolve(spec, Registry.load()))[COMPOSE_FILE].content)
    env = compose["services"]["pipecrate-runtime"]["environment"]
    assert (env["RUNTIME_TIMEZONE"], env["RUNTIME_PUBLIC_URL"]) == (
        "UTC", "https://data.example.com")


# -- generic asset behaviour ----------------------------------------------------------

def asset_registry(tmp_path, assets):
    root = tmp_path / "modules"
    manifest = module("app")
    manifest["spec"]["assets"] = assets
    write_registry(root, [manifest])
    return root


def test_assets_copy_files_verbatim_with_exec_bit_and_excludes(tmp_path):
    root = asset_registry(tmp_path, [{"src": "src", "dest": "deploy/app",
                                      "exclude": ["*.log"]}])
    src = root / "app" / "src"
    (src / "node_modules" / "x").mkdir(parents=True)
    (src / "node_modules" / "x" / "index.js").write_text("ignored")
    (src / "run.sh").write_text("#!/bin/sh\necho {{ not a template }}")
    os.chmod(src / "run.sh", 0o755)
    (src / "debug.log").write_text("ignored")
    files = render_project(resolve(project("app"), Registry.load(root)))
    copied = {p: f for p, f in files.items() if p.startswith("deploy/app/")}
    assert list(copied) == ["deploy/app/run.sh"]
    assert copied["deploy/app/run.sh"].content == "#!/bin/sh\necho {{ not a template }}"
    assert copied["deploy/app/run.sh"].executable


def test_binary_and_symlinked_assets_are_rejected(tmp_path):
    root = asset_registry(tmp_path, [{"src": "src", "dest": "deploy/app"}])
    src = root / "app" / "src"
    src.mkdir()
    (src / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
    registry = Registry.load(root)
    with pytest.raises(GenerationError, match="not UTF-8"):
        render_project(resolve(project("app"), registry))
    (src / "logo.png").unlink()
    (src / "link").symlink_to(tmp_path)
    with pytest.raises(GenerationError, match="symlink"):
        render_project(resolve(project("app"), registry))


def test_missing_asset_source_is_a_registry_error(tmp_path):
    root = asset_registry(tmp_path, [{"src": "nope", "dest": "deploy/app"}])
    with pytest.raises(RegistryError):
        Registry.load(root)


def test_asset_destination_must_stay_inside_the_project(tmp_path):
    root = asset_registry(tmp_path, [{"src": "src", "dest": "../outside"}])
    with pytest.raises(RegistryError):
        Registry.load(root)
