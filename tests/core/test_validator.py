import pytest

from pipecrate.errors import IssueCode, SpecError
from pipecrate.validator import load_spec, validate

from conftest import module, project


def codes(report):
    return [i.code for i in report.issues]


def test_minio_without_image_fails_with_actionable_hint(shipped_registry):
    report = validate(project("minio"), shipped_registry)
    issue = next(i for i in report.issues if i.code is IssueCode.INVALID_CONFIG)
    assert not report.ok
    assert "'image' is a required property" in issue.message
    assert "no longer publishes official images" in issue.hint


def test_latest_tag_rejected(shipped_registry):
    report = validate(project("trino", trino={"image": "trinodb/trino:latest"}), shipped_registry)
    assert IssueCode.INVALID_CONFIG in codes(report)


def test_unknown_config_key_rejected(shipped_registry):
    report = validate(project("trino", trino={"workers": 3}), shipped_registry)
    assert IssueCode.INVALID_CONFIG in codes(report)


def test_plaintext_secret_rejected(shipped_registry):
    report = validate(project("trino", trino={"auth": {"password": "hunter2"}}), shipped_registry)
    assert IssueCode.PLAINTEXT_SECRET in codes(report)


def test_port_conflict(shipped_registry):
    spec = project("trino", "minio",
                   minio={"image": "example.invalid/minio:1", "ports": {"api": 8080,
                                                                         "console": 9001}})
    report = validate(spec, shipped_registry)
    issue = next(i for i in report.issues if i.code is IssueCode.PORT_CONFLICT)
    assert "8080" in issue.message


def test_valid_trino_project(shipped_registry):
    report = validate(project("trino"), shipped_registry)
    assert report.ok and report.issues == []


def test_port_conflict_with_fixture_modules(make_registry):
    ports = [{"name": "http", "config": "config.port"}]
    registry = make_registry(module("a", ports=ports), module("b", ports=ports))
    spec = project("a", "b", a={"port": 7000}, b={"port": 7000})
    assert IssueCode.PORT_CONFLICT in codes(validate(spec, registry))


class TestLoadSpec:
    def test_missing(self, tmp_path):
        with pytest.raises(SpecError, match="not found"):
            load_spec(tmp_path)

    def test_invalid_yaml(self, tmp_path):
        (tmp_path / "pipecrate.yaml").write_text("metadata: [unclosed")
        with pytest.raises(SpecError, match="cannot parse"):
            load_spec(tmp_path)

    def test_schema_errors_become_issues(self, tmp_path):
        (tmp_path / "pipecrate.yaml").write_text("metadata: {name: Bad Name}\n")
        with pytest.raises(SpecError) as exc:
            load_spec(tmp_path)
        assert exc.value.issues[0].code is IssueCode.INVALID_SPEC
        assert "metadata.name" in exc.value.issues[0].message

    def test_example_project_loads(self):
        from conftest import REPO_ROOT
        spec = load_spec(REPO_ROOT / "examples" / "minio-trino")
        assert set(spec.enabled_modules()) == {"minio", "trino"}


@pytest.mark.parametrize("bucket", ["Bronze", "a", "x; rm -rf /", "$(id)", "-lead"])
def test_seaweedfs_bucket_names_are_strict(shipped_registry, bucket):
    report = validate(project("seaweedfs", seaweedfs={"buckets": [bucket]}), shipped_registry)
    assert IssueCode.INVALID_CONFIG in codes(report)


def test_two_storage_providers_are_ambiguous_only_when_consumed(shipped_registry):
    spec = project("seaweedfs", "minio", "trino",
                   minio={"image": "example.invalid/minio:1", "ports": {"api": 9100,
                                                                         "console": 9101}})
    assert validate(spec, shipped_registry).ok is True
    spec = project("seaweedfs", "minio", "trino",
                   minio={"image": "example.invalid/minio:1", "ports": {"api": 9100,
                                                                         "console": 9101}},
                   trino={"lakehouse": {"enabled": True}})
    assert IssueCode.AMBIGUOUS_PROVIDER in codes(validate(spec, shipped_registry))
