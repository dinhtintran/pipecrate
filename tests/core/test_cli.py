import json

from typer.testing import CliRunner

from pipecrate.cli import app
from pipecrate.errors import ExitCode

from conftest import REPO_ROOT

runner = CliRunner()


def invoke(*args):
    return runner.invoke(app, [str(a) for a in args])


def test_modules_list_json():
    result = invoke("modules", "list", "--json")
    assert result.exit_code == 0
    assert {"minio", "trino"} <= {row["id"] for row in json.loads(result.stdout)}


def test_init_plan_generate_flow(tmp_path):
    target = tmp_path / "demo"
    assert invoke("init", "demo", "-m", "trino", "--dir", target).exit_code == 0
    assert "mode:" not in (target / "pipecrate.yaml").read_text()  # no nulls written

    planned = invoke("plan", "-p", target, "--json")
    assert planned.exit_code == 0
    assert {f["action"] for f in json.loads(planned.stdout)["fileChanges"]} == {"create"}
    assert not (target / "deploy").exists()  # plan writes nothing

    assert invoke("generate", "-p", target).exit_code == 0
    assert (target / "deploy/compose/compose.yaml").is_file()


def test_init_refuses_unknown_modules_and_existing_spec(tmp_path):
    assert invoke("init", "demo", "-m", "kafka", "--dir", tmp_path / "x").exit_code != 0
    invoke("init", "demo", "-m", "trino", "--dir", tmp_path / "y")
    assert invoke("init", "demo", "-m", "trino", "--dir", tmp_path / "y").exit_code != 0


def test_validate_exit_codes(tmp_path):
    example = REPO_ROOT / "examples" / "minio-trino"
    assert invoke("validate", "-p", example).exit_code == ExitCode.VALIDATION

    (tmp_path / "pipecrate.yaml").write_text(
        "metadata: {name: p}\nspec: {modules: {kafka: {}}}\n")
    result = invoke("validate", "-p", tmp_path, "--json")
    assert result.exit_code == ExitCode.UNSUPPORTED
    assert json.loads(result.stdout)["issues"][0]["code"] == "unknown_module"

    (tmp_path / "pipecrate.yaml").write_text(
        "metadata: {name: p}\nspec: {modules: {trino: {config: {lakehouse: {enabled: true}}}}}\n")
    assert invoke("validate", "-p", tmp_path).exit_code == ExitCode.MISSING_DEPENDENCY


def test_generate_refuses_invalid_project():
    result = invoke("generate", "-p", REPO_ROOT / "examples" / "minio-trino")
    assert result.exit_code == ExitCode.VALIDATION


def test_deploy_needs_module_or_all(tmp_path):
    assert invoke("deploy", "-p", tmp_path).exit_code == ExitCode.VALIDATION


def test_runtime_commands_need_generated_project(tmp_path):
    assert invoke("status", "-p", tmp_path).exit_code == ExitCode.RUNTIME


def test_down_volumes_requires_confirmation(tmp_path):
    result = runner.invoke(app, ["down", "-p", str(tmp_path), "--volumes"], input="n\n")
    assert result.exit_code == ExitCode.CANCELLED
