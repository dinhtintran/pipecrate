"""File-backed module registry.

Each `modules/<id>/module.yaml` is loaded and validated. Adding a module means adding a
directory; no core code changes are needed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, SchemaError
from pydantic import ValidationError

from pipecrate.errors import Issue, IssueCode, RegistryError, error
from pipecrate.io import load_yaml, modules_dir
from pipecrate.models.module import ModuleManifest


@dataclass(frozen=True)
class RegisteredModule:
    manifest: ModuleManifest
    root: Path
    defaults: dict[str, Any] = field(default_factory=dict)
    schema: dict[str, Any] | None = None

    @property
    def id(self) -> str:
        return self.manifest.id

    def path(self, relative: str) -> Path:
        return self.root / relative


class Registry:
    def __init__(self, modules: dict[str, RegisteredModule]):
        self._modules = dict(sorted(modules.items()))

    def __contains__(self, module_id: str) -> bool:
        return module_id in self._modules

    def __iter__(self):
        return iter(self._modules.values())

    def get(self, module_id: str) -> RegisteredModule:
        return self._modules[module_id]

    def ids(self) -> list[str]:
        return list(self._modules)

    def providers_of(self, capability: str) -> list[RegisteredModule]:
        return [m for m in self._modules.values() if capability in m.manifest.capabilities]

    @classmethod
    def load(cls, root: Path | None = None) -> Registry:
        root = root or modules_dir()
        if not root.is_dir():
            raise RegistryError(f"modules directory not found: {root}")
        modules: dict[str, RegisteredModule] = {}
        issues: list[Issue] = []
        for manifest_path in sorted(root.glob("*/module.yaml")):
            try:
                module = _load_module(manifest_path)
            except RegistryError as exc:
                issues.extend(exc.issues)
                continue
            if module.id != manifest_path.parent.name:
                folder = manifest_path.parent.name
                issues.append(_invalid(manifest_path, f"metadata.id {module.id!r} must match "
                                                      f"directory name {folder!r}"))
                continue
            modules[module.id] = module
        if issues:
            raise RegistryError("module registry is invalid", issues)
        return cls(modules)


def _invalid(path: Path, message: str) -> Issue:
    return error(IssueCode.INVALID_MANIFEST, f"{path}: {message}", module=path.parent.name)


def _load_module(manifest_path: Path) -> RegisteredModule:
    root = manifest_path.parent
    try:
        manifest = ModuleManifest.model_validate(load_yaml(manifest_path) or {})
    except (ValidationError, yaml.YAMLError) as exc:
        raise RegistryError("invalid manifest", [_invalid(manifest_path, str(exc))]) from exc

    spec = manifest.spec
    referenced = [spec.configuration.schema_, spec.configuration.defaults, spec.docs]
    referenced += [f.template for f in spec.files]
    referenced += [spec.compose.template] if spec.compose else []
    missing = [p for p in referenced if p and not (root / p).is_file()]
    missing += [a.src for a in spec.assets if not (root / a.src).exists()]
    if missing:
        raise RegistryError("missing files", [_invalid(manifest_path, f"missing files: {missing}")])

    try:
        config = spec.configuration
        defaults = load_yaml(root / config.defaults) if config.defaults else {}
        schema = None
        if spec.configuration.schema_:
            schema = json.loads((root / spec.configuration.schema_).read_text(encoding="utf-8"))
            # Defaults may be intentionally incomplete (values with no safe default, such as a
            # user-chosen image); the merged per-project config is validated by the validator.
            Draft202012Validator.check_schema(schema)
    except (yaml.YAMLError, json.JSONDecodeError, SchemaError) as exc:
        raise RegistryError("invalid config files", [_invalid(manifest_path, str(exc))]) from exc
    if not isinstance(defaults or {}, dict):
        raise RegistryError("invalid defaults", [_invalid(manifest_path, "defaults must be a map")])
    return RegisteredModule(manifest=manifest, root=root, defaults=defaults or {}, schema=schema)
