import pytest

from pipecrate.projects import FolderError, ProjectNotFound, ProjectRegistry
from pipecrate.service import ProjectService


@pytest.fixture
def root(tmp_path):
    return (tmp_path / "home").resolve()


@pytest.fixture
def registry(tmp_path, root):
    root.mkdir()
    return ProjectRegistry(file=tmp_path / "state" / "projects.yaml", roots=[root])


def make_project(service, folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    service.init(folder, name, ["trino"])
    return folder


class TestCheckFolder:
    def test_accepts_new_subfolder(self, registry, root):
        assert registry.check_folder(str(root / "work" / "cdp")) == root / "work" / "cdp"

    @pytest.mark.parametrize("bad", ["", "relative/path", "/etc", "/"])
    def test_rejects_outside_or_relative(self, registry, bad):
        with pytest.raises(FolderError):
            registry.check_folder(bad)

    def test_rejects_root_itself_hidden_and_traversal(self, registry, root):
        for bad in [root, root / ".ssh" / "x", root / "a" / ".." / ".." / "escape"]:
            with pytest.raises(FolderError):
                registry.check_folder(str(bad))

    def test_rejects_symlink_escape(self, registry, root, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        (root / "link").symlink_to(outside)
        with pytest.raises(FolderError, match="outside"):
            registry.check_folder(str(root / "link" / "proj"))

    def test_rejects_files(self, registry, root):
        (root / "file.txt").write_text("x")
        with pytest.raises(FolderError, match="not a folder"):
            registry.check_folder(str(root / "file.txt"))


def test_describe(registry, root, shipped_registry):
    assert registry.describe(root / "new").exists is False
    (root / "full").mkdir()
    (root / "full" / "notes.txt").write_text("x")
    assert registry.describe(root / "full").empty is False
    make_project(ProjectService(shipped_registry), root / "proj", "proj")
    assert registry.describe(root / "proj").project == "proj"


def test_add_list_get_remove(registry, root, shipped_registry):
    service = ProjectService(shipped_registry)
    folder = make_project(service, root / "clients" / "acme", "acme-platform")
    ref = registry.add(folder)
    assert (ref.id, ref.path) == ("acme-platform", folder)
    assert registry.get("acme-platform") == folder
    assert [r.id for r in registry.list()] == ["acme-platform"]

    registry.add(folder)  # idempotent
    assert len(registry.list()) == 1

    registry.remove("acme-platform")
    assert registry.list() == [] and (folder / "pipecrate.yaml").exists()  # files kept
    with pytest.raises(ProjectNotFound):
        registry.remove("acme-platform")


def test_same_id_in_two_folders_is_refused(registry, root, shipped_registry):
    service = ProjectService(shipped_registry)
    registry.add(make_project(service, root / "a", "dup"))
    with pytest.raises(FolderError, match="already registered"):
        registry.add(make_project(service, root / "b", "dup"))


def test_missing_folder_is_reported(registry, root, shipped_registry):
    folder = make_project(ProjectService(shipped_registry), root / "gone", "gone")
    registry.add(folder)
    (folder / "pipecrate.yaml").unlink()
    assert registry.list()[0].exists is False
    with pytest.raises(ProjectNotFound, match="no longer"):
        registry.get("gone")


def test_add_requires_spec(registry, root):
    (root / "empty").mkdir()
    with pytest.raises(FolderError, match="no pipecrate.yaml"):
        registry.add(root / "empty")
