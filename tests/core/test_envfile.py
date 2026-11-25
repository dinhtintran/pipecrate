""".env completion: Python (`sync_env`) and the generated `scripts/init-env.sh` agree."""

import shutil
import stat
import subprocess

import pytest

from pipecrate.envfile import sync_env
from pipecrate.generator import render_project
from pipecrate.registry import Registry
from pipecrate.resolver import resolve

from conftest import project

EXAMPLE = "# comment\n\n# Postgres\nPOSTGRES_ADMIN_PASSWORD=__GENERATE__\nOPTIONAL_TOKEN=\n"


def values(path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if "=" in line and not line.startswith("#"))


def test_creates_env_with_generated_values_and_private_mode(tmp_path):
    (tmp_path / ".env.example").write_text(EXAMPLE)
    assert sync_env(tmp_path) == ["POSTGRES_ADMIN_PASSWORD", "OPTIONAL_TOKEN"]
    env = values(tmp_path / ".env")
    assert len(env["POSTGRES_ADMIN_PASSWORD"]) == 32 and env["POSTGRES_ADMIN_PASSWORD"].isalnum()
    assert env["OPTIONAL_TOKEN"] == ""
    assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600
    assert "# comment" in (tmp_path / ".env").read_text()


def test_appends_only_missing_variables_and_keeps_values(tmp_path):
    (tmp_path / ".env.example").write_text(EXAMPLE + "NEW_SECRET=__GENERATE__\n")
    (tmp_path / ".env").write_text("POSTGRES_ADMIN_PASSWORD=keep-me\nOPTIONAL_TOKEN=x")
    assert sync_env(tmp_path) == ["NEW_SECRET"]
    env = values(tmp_path / ".env")
    assert env["POSTGRES_ADMIN_PASSWORD"] == "keep-me" and env["OPTIONAL_TOKEN"] == "x"
    assert len(env["NEW_SECRET"]) == 32
    assert sync_env(tmp_path) == []  # idempotent


def test_no_example_means_nothing_to_do(tmp_path):
    assert sync_env(tmp_path) == []
    assert not (tmp_path / ".env").exists()


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_init_env_script_appends_missing_variables(tmp_path):
    files = render_project(resolve(project("postgres"), Registry.load()))
    for name in ("scripts/lib.sh", "scripts/init-env.sh"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(files[name].content)
    (tmp_path / ".env.example").write_text(EXAMPLE + "NEW_SECRET=__GENERATE__\n")
    (tmp_path / ".env").write_text("POSTGRES_ADMIN_PASSWORD=keep-me\n")

    out = subprocess.run(["bash", "scripts/init-env.sh"], cwd=tmp_path, capture_output=True,
                         text=True, check=True).stdout
    assert "Added to .env: OPTIONAL_TOKEN NEW_SECRET" in out
    env = values(tmp_path / ".env")
    assert env["POSTGRES_ADMIN_PASSWORD"] == "keep-me" and len(env["NEW_SECRET"]) == 32
    again = subprocess.run(["bash", "scripts/init-env.sh"], cwd=tmp_path, capture_output=True,
                           text=True, check=True).stdout
    assert "nothing to do" in again
