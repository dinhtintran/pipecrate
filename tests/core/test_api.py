import pytest
from fastapi.testclient import TestClient

from pipecrate.api import create_app
from pipecrate.projects import ProjectRegistry
from pipecrate.service import ProjectService

HEADERS = {"X-PipeCrate-Client": "test"}


@pytest.fixture
def root(tmp_path):
    path = (tmp_path / "home").resolve()
    path.mkdir()
    return path


@pytest.fixture
def app(tmp_path, root, shipped_registry):
    registry = ProjectRegistry(file=tmp_path / "state" / "projects.yaml", roots=[root])
    return create_app(registry, ProjectService(shipped_registry))


@pytest.fixture
def client(app):
    return TestClient(app, base_url="http://localhost", headers=HEADERS)


def create(client, root, name="demo", modules=("trino",), folder=None, **extra):
    return client.post("/api/projects", json={
        "name": name, "modules": list(modules), "path": str(folder or root / name), **extra})


def test_modules_include_schema_and_defaults(client):
    modules = {m["id"]: m for m in client.get("/api/modules").json()}
    assert modules["trino"]["defaults"]["ports"]["http"] == 8080
    assert modules["minio"]["schema"]["required"] == ["image", "ports"]


def test_create_in_chosen_folder(client, root):
    folder = root / "clients" / "acme"
    created = create(client, root, folder=folder)
    assert created.status_code == 201, created.json()
    assert created.json()["path"] == str(folder)
    assert (folder / "pipecrate.yaml").is_file()
    projects = client.get("/api/projects").json()
    assert [(p["id"], p["path"]) for p in projects] == [("demo", str(folder))]


def test_create_refuses_bad_folders(client, root):
    assert create(client, root, folder="/etc/demo").status_code == 400
    assert create(client, root, folder=root / ".hidden").status_code == 400
    assert create(client, root, folder="relative").status_code == 400


def test_non_empty_folder_needs_confirmation(client, root):
    folder = root / "existing"
    folder.mkdir()
    (folder / "notes.md").write_text("mine")
    assert create(client, root, folder=folder).status_code == 400
    assert create(client, root, folder=folder, adoptExisting=True).status_code == 201
    assert (folder / "notes.md").read_text() == "mine"


def test_duplicate_name_or_existing_project_refused(client, root):
    create(client, root)
    assert create(client, root, folder=root / "other").status_code == 400  # same id
    assert create(client, root, name="again", folder=root / "demo").status_code == 400


def test_open_and_forget(client, root, app):
    create(client, root)
    client.delete("/api/projects/demo")
    assert client.get("/api/projects").json() == []
    assert (root / "demo" / "pipecrate.yaml").exists()  # forgetting keeps files

    opened = client.post("/api/projects/open", json={"path": str(root / "demo")})
    assert opened.status_code == 200 and opened.json()["id"] == "demo"
    assert client.post("/api/projects/open", json={"path": str(root)}).status_code == 400


def test_browse_and_check(client, root):
    create(client, root, folder=root / "work" / "demo")
    (root / ".secret").mkdir()
    top = client.get("/api/folders/browse").json()
    assert top["path"] == str(root) and top["parent"] is None
    assert [e["name"] for e in top["entries"]] == ["work"]  # hidden folders not listed

    work = client.get("/api/folders/browse", params={"path": str(root / "work")}).json()
    assert work["entries"] == [{"name": "demo", "path": str(root / "work" / "demo"),
                                "isProject": True}]
    assert work["parent"] == str(root)
    assert client.get("/api/folders/browse", params={"path": "/etc"}).status_code == 400

    check = client.get("/api/folders/check", params={"path": str(root / "new")}).json()
    assert check == {"ok": True, "path": str(root / "new"), "exists": False, "empty": True,
                     "project": None}
    assert client.get("/api/folders/check", params={"path": "/etc"}).json()["ok"] is False


def test_unknown_project(client):
    assert client.get("/api/projects/nope").status_code == 404


def test_save_spec_reports_but_allows_invalid_drafts(client, root):
    spec = create(client, root).json()["spec"]
    spec["spec"]["modules"]["minio"] = {"enabled": True}
    saved = client.put("/api/projects/demo/spec", json={"spec": spec})
    assert saved.status_code == 200 and saved.json()["validation"]["ok"] is False

    spec["metadata"]["industry"] = "ecommerce"
    saved = client.put("/api/projects/demo/spec", json={"spec": spec})
    assert saved.json()["spec"]["metadata"]["industry"] == "ecommerce"
    assert "industry: ecommerce" in (root / "demo" / "pipecrate.yaml").read_text()

    spec["spec"]["modules"]["kafka"] = {"enabled": True}
    assert client.put("/api/projects/demo/spec", json={"spec": spec}).status_code == 422

    spec["metadata"]["name"] = "renamed"
    del spec["spec"]["modules"]["kafka"]
    assert client.put("/api/projects/demo/spec", json={"spec": spec}).status_code == 422


def test_plan_then_generate_into_chosen_folder(client, root):
    folder = root / "projects" / "demo"
    create(client, root, folder=folder)
    planned = client.post("/api/projects/demo/plan").json()
    assert {f["action"] for f in planned["plan"]["fileChanges"]} == {"create"}
    assert not (folder / "deploy").exists()

    generated = client.post("/api/projects/demo/generate", json={})
    assert generated.status_code == 200 and len(generated.json()["applied"]) == 17
    assert (folder / "deploy" / "compose" / "compose.yaml").is_file()
    assert client.get("/api/projects/demo").json()["generated"] is True


def test_generate_invalid_project_is_422(client, root):
    create(client, root, modules=("minio",))
    response = client.post("/api/projects/demo/generate", json={})
    assert response.status_code == 422
    assert response.json()["issues"][0]["code"] == "invalid_config"


def test_runtime_before_generate_is_502(client, root):
    create(client, root)
    assert client.get("/api/projects/demo/runtime/status").status_code == 502


def test_deleting_volumes_needs_confirmation(client, root):
    create(client, root)
    client.post("/api/projects/demo/generate", json={})
    response = client.post("/api/projects/demo/runtime/down", json={"removeVolumes": True})
    assert response.status_code == 409


def test_mutations_require_client_header(app):
    bare = TestClient(app, base_url="http://localhost")
    assert bare.post("/api/projects", json={"name": "x", "path": "/x"}).status_code == 403
    assert bare.get("/api/modules").status_code == 200


def test_non_local_host_rejected(app):
    assert TestClient(app, base_url="http://attacker.example").get("/api/health").status_code \
        == 400
