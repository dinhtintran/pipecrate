import pytest
from pydantic import ValidationError

from pipecrate.models.conditions import Condition
from pipecrate.models.module import FileSpec, ModuleManifest
from pipecrate.models.project import ProjectSpec

from conftest import module


class TestCondition:
    def test_equals_and_in(self):
        assert Condition(path="config.a.b", equals=True).evaluate("x", {"a": {"b": True}})
        assert not Condition(path="config.a.b", equals=True).evaluate("x", {"a": {"b": False}})
        assert Condition.model_validate({"path": "mode", "in": ["job", "x"]}).evaluate("x", {})

    def test_missing_path_is_false(self):
        assert not Condition(path="config.nope", equals=None).evaluate("x", {})

    @pytest.mark.parametrize("path", ["config", "foo.bar", "config.__class__.x; rm", "mode.x"])
    def test_rejects_paths_outside_grammar(self, path):
        with pytest.raises(ValidationError):
            Condition(path=path, equals=1)

    def test_requires_exactly_one_operator(self):
        with pytest.raises(ValidationError):
            Condition(path="mode")
        with pytest.raises(ValidationError):
            Condition.model_validate({"path": "mode", "equals": "a", "in": ["a"]})


class TestFileSpec:
    @pytest.mark.parametrize("dest", ["../escape", "/etc/passwd", "a/../../b", ""])
    def test_rejects_unsafe_paths(self, dest):
        with pytest.raises(ValidationError):
            FileSpec(template="t.j2", dest=dest)


class TestModuleManifest:
    def test_valid(self):
        manifest = ModuleManifest.model_validate(module("svc", provides=["a.b"]))
        assert manifest.capabilities == {"a.b"} and manifest.services == ["svc"]

    def test_logical_module_cannot_define_services(self):
        data = module("lib", kind="logical")
        data["spec"]["compose"] = {"template": "c.j2", "services": ["lib"]}
        with pytest.raises(ValidationError, match="must not define compose"):
            ModuleManifest.model_validate(data)

    def test_service_targeting_compose_needs_compose(self):
        data = module("svc")
        del data["spec"]["compose"]
        with pytest.raises(ValidationError, match="need a 'compose' section"):
            ModuleManifest.model_validate(data)

    def test_unknown_fields_rejected(self):
        data = module("svc")
        data["spec"]["requiredWhen"] = "config.x == 1"
        with pytest.raises(ValidationError):
            ModuleManifest.model_validate(data)


class TestProjectSpec:
    def test_defaults(self):
        spec = ProjectSpec.model_validate({"metadata": {"name": "cdp"}})
        assert spec.spec.deployment.target == "compose"
        assert spec.spec.deployment.bindAddress == "127.0.0.1"
        assert spec.compose_project_name == "cdp"

    @pytest.mark.parametrize("name", ["Customer", "-x", "has space", "a" * 70])
    def test_rejects_bad_names(self, name):
        with pytest.raises(ValidationError):
            ProjectSpec.model_validate({"metadata": {"name": name}})

    def test_industry_is_optional_and_slug_only(self):
        assert ProjectSpec.model_validate({"metadata": {"name": "p"}}).metadata.industry is None
        spec = ProjectSpec.model_validate({"metadata": {"name": "p", "industry": "ecommerce"}})
        assert spec.metadata.industry == "ecommerce"
        with pytest.raises(ValidationError):
            ProjectSpec.model_validate({"metadata": {"name": "p", "industry": "E-commerce!"}})

    def test_rejects_non_id_module_keys(self):
        with pytest.raises(ValidationError, match="module keys"):
            ProjectSpec.model_validate({"metadata": {"name": "p"},
                                        "spec": {"modules": {"icebergCatalog": {}}}})

    def test_rejects_unsupported_target(self):
        with pytest.raises(ValidationError):
            ProjectSpec.model_validate({"metadata": {"name": "p"},
                                        "spec": {"deployment": {"target": "kubernetes"}}})

    def test_enabled_modules_filters_and_sorts(self):
        spec = ProjectSpec.model_validate({"metadata": {"name": "p"}, "spec": {"modules": {
            "b": {}, "a": {}, "c": {"enabled": False}}}})
        assert list(spec.enabled_modules()) == ["a", "b"]
