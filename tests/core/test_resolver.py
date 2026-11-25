from pipecrate.errors import ExitCode, IssueCode, exit_code_for
from pipecrate.resolver import resolve

from conftest import module, project

LAKEHOUSE_DEP = {"capability": "iceberg.catalog",
                 "when": {"path": "config.lakehouse", "equals": True}, "reason": "tables"}


def codes(resolution):
    return [i.code for i in resolution.issues]


def catalog_stack(make_registry, **overrides):
    """store <- catalog -> metastore-db (implicit); engine -> catalog when lakehouse."""
    return make_registry(
        module("store", provides=["object.storage"]),
        module("metastore-db", provides=["metadata.db"], implicit=True),
        module("catalog", provides=["iceberg.catalog"], deps=[
            {"capability": "metadata.db", "reason": "catalog metadata"},
            {"capability": "object.storage", "reason": "table data"}]),
        module("engine", provides=["sql.query"], deps=[LAKEHOUSE_DEP]),
        *overrides.get("extra", []),
    )


def test_selected_modules_only(make_registry):
    registry = catalog_stack(make_registry)
    result = resolve(project("engine"), registry)
    assert result.ok
    assert list(result.modules) == ["engine"]  # conditional dependency is off


def test_implicit_provider_added_with_reason(make_registry):
    registry = catalog_stack(make_registry)
    result = resolve(project("catalog", "store", "engine", engine={"lakehouse": True}), registry)
    assert result.ok, result.issues
    implicit = result.implicit()
    assert [m.id for m in implicit] == ["metastore-db"]
    assert implicit[0].reason == "required by catalog for metadata.db"
    assert {(e.consumer, e.provider) for e in result.edges} == {
        ("catalog", "metastore-db"), ("catalog", "store"), ("engine", "catalog")}
    assert result.order == ["metastore-db", "store", "catalog", "engine"]


def test_missing_dependency_names_candidates(make_registry):
    registry = catalog_stack(make_registry)
    result = resolve(project("engine", engine={"lakehouse": True}), registry)
    issue = next(i for i in result.issues if i.code is IssueCode.MISSING_DEPENDENCY)
    assert issue.module == "engine" and "catalog" in issue.hint
    assert exit_code_for(result.issues) is ExitCode.MISSING_DEPENDENCY


def test_capability_without_any_provider(make_registry):
    registry = make_registry(module("engine", deps=[LAKEHOUSE_DEP]))
    result = resolve(project("engine", engine={"lakehouse": True}), registry)
    assert codes(result) == [IssueCode.NO_PROVIDER]


def test_implicit_provider_dependencies_are_resolved_too(make_registry):
    registry = make_registry(
        module("app", deps=[{"capability": "db"}]),
        module("db", provides=["db"], implicit=True, deps=[{"capability": "disk"}]),
        module("disk", provides=["disk"], implicit=True),
    )
    result = resolve(project("app"), registry)
    assert result.ok and result.order == ["disk", "db", "app"]


def test_ambiguous_providers(make_registry):
    registry = make_registry(
        module("a", provides=["object.storage"]), module("b", provides=["object.storage"]),
        module("user", deps=[{"capability": "object.storage"}]))
    result = resolve(project("a", "b", "user"), registry)
    assert IssueCode.AMBIGUOUS_PROVIDER in codes(result)


def test_conflicts_reported_once(make_registry):
    registry = make_registry(module("a", conflicts=["b"]), module("b", conflicts=["a"]))
    result = resolve(project("a", "b"), registry)
    assert codes(result) == [IssueCode.CONFLICT]


def test_cycle_detected(make_registry):
    registry = make_registry(
        module("a", provides=["x"], deps=[{"capability": "y"}]),
        module("b", provides=["y"], deps=[{"capability": "x"}]))
    result = resolve(project("a", "b"), registry)
    assert IssueCode.CYCLE in codes(result)
    assert sorted(result.order) == ["a", "b"]


def test_unknown_module(make_registry):
    result = resolve(project("kafka"), make_registry(module("a")))
    assert codes(result) == [IssueCode.UNKNOWN_MODULE]
    assert exit_code_for(result.issues) is ExitCode.UNSUPPORTED


def test_unsupported_mode_target_and_maturity(make_registry):
    registry = make_registry(
        module("only-k8s", kind="service", targets=[]),
        module("legacy", maturity="unsupported"),
        module("beta", maturity="experimental"))
    spec = project("only-k8s", "legacy", "beta")
    spec.spec.modules["beta"].mode = "external"
    found = set(codes(resolve(spec, registry)))
    assert {IssueCode.UNSUPPORTED_TARGET, IssueCode.UNSUPPORTED_MODULE,
            IssueCode.UNSUPPORTED_MODE, IssueCode.EXPERIMENTAL} <= found


def test_logical_modules_need_no_target(make_registry):
    registry = make_registry(module("iceberg", kind="logical", targets=[]))
    assert resolve(project("iceberg"), registry).ok


def test_user_config_merges_over_defaults(shipped_registry):
    result = resolve(project("trino", trino={"ports": {"http": 18080}}), shipped_registry)
    config = result.modules["trino"].config
    assert config["ports"]["http"] == 18080 and config["image"] == "trinodb/trino:484"


def test_trino_lakehouse_is_blocked_until_a_catalog_exists(shipped_registry):
    result = resolve(project("trino", trino={"lakehouse": {"enabled": True}}), shipped_registry)
    assert IssueCode.NO_PROVIDER in codes(result)


def test_batch_selection_never_pulls_streaming(shipped_registry):
    result = resolve(project("trino", "minio"), shipped_registry)
    assert set(result.modules) == {"trino", "minio"}
