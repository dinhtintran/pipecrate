import pytest
import yaml

from pipecrate.errors import RegistryError
from pipecrate.registry import Registry

from conftest import module, write_registry


def test_shipped_modules_load(shipped_registry):
    assert {"minio", "seaweedfs", "trino"} <= set(shipped_registry.ids())
    providers = [m.id for m in shipped_registry.providers_of("object.storage")]
    assert providers == ["minio", "seaweedfs"]


def test_shipped_modules_never_pin_latest(shipped_registry):
    for registered in shipped_registry:
        image = registered.defaults.get("image", "")
        assert not image.endswith((":latest", ":dev")), registered.id


def test_id_must_match_directory(tmp_path):
    root = write_registry(tmp_path / "modules", [module("good")])
    (root / "good").rename(root / "other")
    with pytest.raises(RegistryError) as exc:
        Registry.load(root)
    assert "must match directory" in exc.value.issues[0].message


def test_missing_template_is_reported(tmp_path):
    root = write_registry(tmp_path / "modules", [module("svc")])
    (root / "svc" / "compose.yaml.j2").unlink()
    with pytest.raises(RegistryError) as exc:
        Registry.load(root)
    assert "missing files" in exc.value.issues[0].message


def test_invalid_manifest_collects_issues(tmp_path):
    root = write_registry(tmp_path / "modules", [module("ok"), module("bad")])
    data = yaml.safe_load((root / "bad" / "module.yaml").read_text())
    data["spec"]["runtimeKind"] = "daemon"
    (root / "bad" / "module.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(RegistryError) as exc:
        Registry.load(root)
    assert [i.module for i in exc.value.issues] == ["bad"]


def test_broken_yaml_and_schema_are_issues_not_crashes(tmp_path):
    root = write_registry(tmp_path / "modules", [module("a"), module("b")])
    (root / "a" / "module.yaml").write_text("metadata: [unclosed")
    data = yaml.safe_load((root / "b" / "module.yaml").read_text())
    data["spec"]["configuration"] = {"schema": "schema.json"}
    (root / "b" / "module.yaml").write_text(yaml.safe_dump(data))
    (root / "b" / "schema.json").write_text('{"type": 12}')
    with pytest.raises(RegistryError) as exc:
        Registry.load(root)
    assert sorted(i.module for i in exc.value.issues) == ["a", "b"]


def test_missing_directory(tmp_path):
    with pytest.raises(RegistryError):
        Registry.load(tmp_path / "nope")
