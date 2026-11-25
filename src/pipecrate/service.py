"""ProjectService: the single entry point shared by the CLI and (later) the local API.

UI/CLI -> ProjectService -> validator/resolver -> planner/generator -> deployment adapter
"""

from __future__ import annotations

from pathlib import Path

from pipecrate.adapters.compose import ComposeAdapter
from pipecrate.envfile import sync_env
from pipecrate.errors import GenerationError, SpecError
from pipecrate.io import atomic_write, dump_yaml
from pipecrate.models.project import ModuleSelection, ProjectMetadata, ProjectSpec, ProjectSpecBody
from pipecrate.planner import FileChange, Plan, apply, plan
from pipecrate.registry import Registry
from pipecrate.validator import SPEC_FILENAME, ValidationReport, load_spec, validate


class ProjectService:
    def __init__(self, registry: Registry | None = None):
        self.registry = registry or Registry.load()

    # -- factory operations (files only) --------------------------------------------

    def init(self, project_dir: Path, name: str, modules: list[str],
             description: str = "") -> ProjectSpec:
        """Write a new pipecrate.yaml. Refuses to overwrite an existing one."""
        spec_file = project_dir / SPEC_FILENAME
        if spec_file.exists():
            raise SpecError(f"{spec_file} already exists")
        spec = ProjectSpec(
            metadata=ProjectMetadata(name=name, description=description),
            spec=ProjectSpecBody(modules={m: ModuleSelection() for m in sorted(set(modules))}),
        )
        report = validate(spec, self.registry)
        unknown = [i for i in report.issues if i.code.value == "unknown_module"]
        if unknown:
            raise SpecError("cannot initialise project with unknown modules", unknown)
        atomic_write(spec_file, dump_spec(spec))
        return spec

    def save_spec(self, project_dir: Path, spec: ProjectSpec) -> ValidationReport:
        """Replace pipecrate.yaml with `spec` (comments in the old file are not kept).

        Saving an invalid stack is allowed (drafts); the report says what is wrong. Only
        unknown module IDs are refused, since they can never become valid.
        """
        report = validate(spec, self.registry)
        unknown = [i for i in report.issues if i.code.value == "unknown_module"]
        if unknown:
            raise SpecError("unknown modules", unknown)
        atomic_write(project_dir / SPEC_FILENAME, dump_spec(spec))
        return report

    def validate(self, project_dir: Path) -> ValidationReport:
        return validate(load_spec(project_dir), self.registry)

    def plan(self, project_dir: Path) -> tuple[ValidationReport, Plan | None]:
        """Validate, then compute the file/module plan when validation passes. Read-only."""
        report = self.validate(project_dir)
        if not report.ok:
            return report, None
        return report, plan(_project_root(project_dir), report.resolution)

    def generate(self, project_dir: Path, force: bool = False) -> tuple[Plan, list[FileChange]]:
        report, plan_ = self.plan(project_dir)
        if plan_ is None:
            raise GenerationError("validation failed; fix the errors before generating",
                                  [i for i in report.issues if i.severity.value == "error"])
        return plan_, apply(plan_, force=force)

    # -- runtime operations ---------------------------------------------------------

    def runtime(self, project_dir: Path) -> ComposeAdapter:
        return ComposeAdapter.for_project(_project_root(project_dir))

    def up(self, project_dir: Path, modules: list[str] | None = None,
           wait: bool = True) -> list[str]:
        """Complete `.env` (new modules' secrets), then start. Returns the variables added."""
        adapter = self.runtime(project_dir)
        added = sync_env(adapter.project_dir)
        adapter.up(modules, wait=wait)
        return added


def _project_root(path: Path) -> Path:
    return path if path.is_dir() else path.parent


def dump_spec(spec: ProjectSpec) -> str:
    """Readable pipecrate.yaml: explicit sections, but no nulls or empty module config."""
    data = spec.model_dump(mode="json", exclude_none=True)
    if not data["metadata"].get("description"):
        data["metadata"].pop("description", None)
    for selection in data["spec"]["modules"].values():
        if not selection.get("config"):
            selection.pop("config", None)
    return dump_yaml(data)
