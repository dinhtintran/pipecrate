"""Project validation: spec parsing, dependency resolution and config checks (read-only)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import ValidationError

from pipecrate.errors import Issue, IssueCode, SpecError, error, has_errors
from pipecrate.io import load_yaml
from pipecrate.models.conditions import lookup
from pipecrate.models.project import ProjectSpec
from pipecrate.registry import Registry
from pipecrate.resolver import Resolution, ResolvedModule, resolve

SPEC_FILENAME = "pipecrate.yaml"
_SECRET_KEY = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)", re.IGNORECASE)


def load_spec(path: Path) -> ProjectSpec:
    """Load `pipecrate.yaml` from a project directory or an explicit file path."""
    file = path / SPEC_FILENAME if path.is_dir() else path
    if not file.is_file():
        raise SpecError(f"project spec not found: {file}")
    try:
        data = load_yaml(file)
    except Exception as exc:  # yaml.YAMLError and decoding errors
        raise SpecError(f"cannot parse {file}: {exc}") from exc
    try:
        return ProjectSpec.model_validate(data or {})
    except ValidationError as exc:
        issues = [
            error(IssueCode.INVALID_SPEC, f"{'.'.join(map(str, e['loc'])) or '(root)'}: {e['msg']}")
            for e in exc.errors()
        ]
        raise SpecError(f"invalid project spec: {file}", issues) from exc


@dataclass
class ValidationReport:
    resolution: Resolution
    issues: list[Issue]

    @property
    def ok(self) -> bool:
        return not has_errors(self.issues)


def validate(spec: ProjectSpec, registry: Registry) -> ValidationReport:
    resolution = resolve(spec, registry)
    issues = list(resolution.issues)
    for module in resolution.ordered():
        issues.extend(_check_config(module))
        issues.extend(_check_plaintext_secrets(module.id, module.config))
    issues.extend(_check_ports(resolution))
    return ValidationReport(resolution=resolution, issues=issues)


def _check_config(module: ResolvedModule) -> list[Issue]:
    schema = module.module.schema
    if schema is None:
        return []
    issues = []
    validator = Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(module.config), key=lambda e: list(e.absolute_path)):
        location = ".".join(map(str, err.absolute_path)) or "(root)"
        hint = None
        if err.validator == "required":
            missing = err.message.split("'")[1] if "'" in err.message else ""
            hint = (err.schema.get("properties", {}).get(missing, {}).get("description")
                    if isinstance(err.schema, dict) else None)
        elif isinstance(err.schema, dict):
            hint = err.schema.get("description")
        issues.append(error(IssueCode.INVALID_CONFIG, f"config.{location}: {err.message}",
                            module=module.id, hint=hint))
    return issues


def _check_plaintext_secrets(module_id: str, config: Any, prefix: str = "config") -> list[Issue]:
    issues: list[Issue] = []
    if isinstance(config, dict):
        for key, value in config.items():
            path = f"{prefix}.{key}"
            if _SECRET_KEY.search(str(key)) and isinstance(value, str) and value:
                issues.append(error(
                    IssueCode.PLAINTEXT_SECRET, f"{path} looks like a plaintext secret",
                    module=module_id,
                    hint="pipecrate.yaml must not contain credentials; secrets belong in .env",
                ))
            else:
                issues.extend(_check_plaintext_secrets(module_id, value, path))
    return issues


def _check_ports(resolution: Resolution) -> list[Issue]:
    used: dict[int, str] = {}
    issues: list[Issue] = []
    for module in resolution.ordered():
        for port in module.manifest.spec.ports:
            value = lookup(module.config, port.config.split(".")[1:])
            if not isinstance(value, int):
                continue
            owner = f"{module.id}.{port.name}"
            if value in used:
                issues.append(error(
                    IssueCode.PORT_CONFLICT, f"host port {value} is used by both {used[value]} "
                    f"and {owner}", module=module.id,
                    hint=f"change {port.config} in pipecrate.yaml",
                ))
            else:
                used[value] = owner
    return issues
