import pytest

from pipecrate.generator import COMPOSE_FILE
from pipecrate.lockfile import LOCK_FILENAME, load_lock
from pipecrate.planner import Action, apply, plan
from pipecrate.resolver import resolve

from conftest import project

FAKE_MINIO = {"image": "example.invalid/minio:RELEASE.test"}


@pytest.fixture
def generate(tmp_path, shipped_registry):
    def run(spec, force=False):
        p = plan(tmp_path, resolve(spec, shipped_registry))
        return p, apply(p, force=force)
    return run


def actions(p):
    return {f.path: f.action for f in p.files}


def test_first_run_creates_everything_then_is_a_noop(generate, tmp_path):
    first, applied = generate(project("trino"))
    assert set(actions(first).values()) == {Action.CREATE}
    assert len(applied) == len(first.files)
    assert (tmp_path / "scripts" / "up.sh").stat().st_mode & 0o111
    lock_before = (tmp_path / LOCK_FILENAME).read_text()

    second, applied = generate(project("trino"))
    assert applied == []
    assert set(actions(second).values()) == {Action.UNCHANGED, Action.USER_OWNED}
    assert not second.lock_changed
    assert (tmp_path / LOCK_FILENAME).read_text() == lock_before


def test_config_change_updates_only_affected_files(generate, tmp_path):
    generate(project("trino"))
    p, applied = generate(project("trino", trino={"ports": {"http": 18080}}))
    changed = {c.path for c in applied}
    assert COMPOSE_FILE in changed and "docs/operations.md" in changed
    assert "scripts/up.sh" not in changed
    assert [(m.module, m.change) for m in p.modules] == [("trino", "changed")]
    assert "127.0.0.1:18080:8080" in (tmp_path / COMPOSE_FILE).read_text()


def test_hand_edited_managed_file_is_a_conflict_and_preserved(generate, tmp_path):
    generate(project("trino"))
    compose = tmp_path / COMPOSE_FILE
    compose.write_text(compose.read_text() + "# my tweak\n")

    p, _ = generate(project("trino", trino={"ports": {"http": 18080}}))
    assert actions(p)[COMPOSE_FILE] is Action.CONFLICT
    assert "# my tweak" in compose.read_text()

    again, _ = generate(project("trino", trino={"ports": {"http": 18080}}))
    assert actions(again)[COMPOSE_FILE] is Action.CONFLICT  # stays flagged

    generate(project("trino", trino={"ports": {"http": 18080}}), force=True)
    assert "# my tweak" not in compose.read_text()


def test_seed_files_are_never_overwritten(generate, tmp_path):
    generate(project("trino"))
    readme = tmp_path / "README.md"
    readme.write_text("my own readme\n")
    p, _ = generate(project("trino", "minio", minio=FAKE_MINIO), force=True)
    assert actions(p)["README.md"] is Action.USER_OWNED
    assert readme.read_text() == "my own readme\n"


def test_pre_existing_unmanaged_file_is_not_clobbered(tmp_path, generate):
    (tmp_path / "Makefile").write_text("all:\n\techo mine\n")
    p, _ = generate(project("trino"))
    assert actions(p)["Makefile"] is Action.CONFLICT
    assert "mine" in (tmp_path / "Makefile").read_text()


def test_adding_and_removing_a_module(generate, tmp_path):
    generate(project("trino"))
    added, _ = generate(project("trino", "minio", minio=FAKE_MINIO))
    assert ("minio", "added") in [(m.module, m.change) for m in added.modules]
    assert (tmp_path / "docs/modules/minio.md").exists()

    edited = tmp_path / "docs/modules/minio.md"
    edited.write_text("notes I wrote\n")
    removed, _ = generate(project("trino"))
    assert ("minio", "removed") in [(m.module, m.change) for m in removed.modules]
    assert actions(removed)["docs/modules/minio.md"] is Action.KEEP
    assert edited.exists()
    assert set(load_lock(tmp_path).modules) == {"trino"}


def test_unmodified_files_of_removed_module_are_deleted(generate, tmp_path):
    generate(project("trino", "minio", minio=FAKE_MINIO))
    removed, _ = generate(project("minio", minio=FAKE_MINIO))
    assert actions(removed)["deploy/compose/configs/trino/catalog/tpch.properties"] is Action.DELETE
    assert not (tmp_path / "deploy/compose/configs/trino/catalog/tpch.properties").exists()
