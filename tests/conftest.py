"""Shared fixtures. `make_registry` builds throwaway module catalogs for resolver tests,
so tests never depend on fake modules being shipped in `modules/`."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from pipecrate.models.project import ProjectSpec
from pipecrate.registry import Registry

REPO_ROOT = Path(__file__).resolve().parents[1]


def module(module_id: str, *, kind: str = "service", provides: list[str] | None = None,
           deps: list[dict[str, Any]] | None = None, implicit: bool = False,
           maturity: str = "stable", conflicts: list[str] | None = None,
           modes: list[str] | None = None, targets: list[str] | None = None,
           ports: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "runtimeKind": kind, "maturity": maturity, "modes": modes or ["selfHosted"],
        "targets": ["compose"] if targets is None else targets,
        "implicitProvider": implicit,
        "provides": [{"capability": c} for c in provides or []],
        "dependencies": deps or [], "conflicts": conflicts or [], "ports": ports or [],
    }
    if kind in ("service", "job"):
        spec["compose"] = {"template": "compose.yaml.j2", "services": [module_id],
                           "primaryService": module_id}
    return {"apiVersion": "pipecrate.io/v1alpha1", "kind": "Module",
            "metadata": {"id": module_id, "displayName": module_id.title(),
                         "category": "infrastructure", "description": "test module",
                         "version": "1.0"},
            "spec": spec}


def write_registry(root: Path, manifests: list[dict[str, Any]]) -> Path:
    for manifest in manifests:
        module_dir = root / manifest["metadata"]["id"]
        module_dir.mkdir(parents=True)
        (module_dir / "module.yaml").write_text(yaml.safe_dump(manifest))
        if "compose" in manifest["spec"]:
            name = manifest["metadata"]["id"]
            (module_dir / "compose.yaml.j2").write_text(
                f"services:\n  {name}:\n    image: example.invalid/{name}:1.0\n"
                f"    healthcheck:\n      test: [CMD, 'true']\n")
    return root


@pytest.fixture
def make_registry(tmp_path):
    def factory(*manifests: dict[str, Any]) -> Registry:
        return Registry.load(write_registry(tmp_path / "modules", list(manifests)))
    return factory


def project(*enabled: str, name: str = "test-project", **module_config: dict) -> ProjectSpec:
    modules = {m: {"enabled": True} for m in enabled}
    for module_id, config in module_config.items():
        modules.setdefault(module_id.replace("_", "-"), {"enabled": True})["config"] = config
    return ProjectSpec.model_validate({"metadata": {"name": name}, "spec": {"modules": modules}})


@pytest.fixture
def shipped_registry() -> Registry:
    return Registry.load(REPO_ROOT / "modules")


@pytest.fixture(autouse=True)
def isolated_state(tmp_path_factory, monkeypatch):
    """Never touch the real ~/.pipecrate; project folders may live under the test tmp dir."""
    state = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("PIPECRATE_STATE_DIR", str(state))
    monkeypatch.setenv("PIPECRATE_ALLOWED_ROOTS", str(Path(tempfile.gettempdir()).resolve()))
    return state
