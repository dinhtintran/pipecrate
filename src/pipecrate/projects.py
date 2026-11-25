"""Project registry: which folders on this machine are PipeCrate projects.

Users choose any working folder for a project (inside the allowed roots, by default the
home directory). The registry remembers `project id -> folder` in
`~/.pipecrate/projects.yaml` so the UI and CLI can manage those folders later. The
registry only stores references: unregistering never deletes files.

Folder rules (the local API writes files, so paths are validated strictly):
- absolute, resolved (symlinks followed) and strictly inside an allowed root;
- no hidden path components (protects ~/.ssh, ~/.config, ...).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from pipecrate.errors import SpecError
from pipecrate.io import atomic_write, dump_yaml, load_yaml
from pipecrate.models.module import ID_PATTERN
from pipecrate.validator import SPEC_FILENAME, load_spec

REGISTRY_FILENAME = "projects.yaml"


class ProjectNotFound(SpecError):
    pass


class FolderError(SpecError):
    pass


def state_dir() -> Path:
    return Path(os.environ.get("PIPECRATE_STATE_DIR", Path.home() / ".pipecrate"))


def allowed_roots() -> list[Path]:
    raw = os.environ.get("PIPECRATE_ALLOWED_ROOTS")
    roots = [Path(p) for p in raw.split(os.pathsep) if p] if raw else [Path.home()]
    return [r.expanduser().resolve() for r in roots]


class _Entry(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    path: str


class _File(BaseModel):
    projects: list[_Entry] = Field(default_factory=list)


@dataclass(frozen=True)
class ProjectRef:
    id: str
    path: Path

    @property
    def exists(self) -> bool:
        return (self.path / SPEC_FILENAME).is_file()


@dataclass(frozen=True)
class FolderInfo:
    path: Path
    exists: bool
    empty: bool
    project: str | None  # project id when the folder already holds a pipecrate.yaml


class ProjectRegistry:
    def __init__(self, file: Path | None = None, roots: list[Path] | None = None):
        self.file = file or state_dir() / REGISTRY_FILENAME
        self.roots = roots or allowed_roots()

    # -- folders ---------------------------------------------------------------------

    def check_folder(self, raw: str | Path) -> Path:
        """Validate a user-supplied folder path and return it resolved."""
        text = str(raw).strip()
        if not text:
            raise FolderError("folder path is empty")
        path = Path(text).expanduser()
        if not path.is_absolute():
            raise FolderError(f"folder must be an absolute path: {text}")
        resolved = path.resolve()
        root = next((r for r in self.roots if resolved.is_relative_to(r)), None)
        if root is None:
            raise FolderError(f"{resolved} is outside the allowed locations: "
                              f"{', '.join(map(str, self.roots))}",)
        if resolved == root:
            raise FolderError(f"choose a sub-folder of {root}, not the folder itself")
        if any(part.startswith(".") for part in resolved.relative_to(root).parts):
            raise FolderError("hidden folders (starting with '.') cannot be used")
        if resolved.exists() and not resolved.is_dir():
            raise FolderError(f"{resolved} exists and is not a folder")
        return resolved

    def describe(self, raw: str | Path) -> FolderInfo:
        path = self.check_folder(raw)
        if not path.exists():
            return FolderInfo(path, exists=False, empty=True, project=None)
        project = None
        if (path / SPEC_FILENAME).is_file():
            try:
                project = load_spec(path).name
            except SpecError:
                project = "(invalid pipecrate.yaml)"
        return FolderInfo(path, exists=True, empty=not any(path.iterdir()), project=project)

    # -- registry --------------------------------------------------------------------

    def _read(self) -> list[_Entry]:
        if not self.file.is_file():
            return []
        try:
            return _File.model_validate(load_yaml(self.file) or {}).projects
        except (ValidationError, OSError) as exc:
            raise SpecError(f"{self.file} is corrupt; fix or delete it: {exc}") from exc

    def _write(self, entries: list[_Entry]) -> None:
        data = _File(projects=sorted(entries, key=lambda e: e.id)).model_dump()
        atomic_write(self.file, "# Projects known to PipeCrate (references only).\n"
                     + dump_yaml(data))

    def list(self) -> list[ProjectRef]:
        return [ProjectRef(e.id, Path(e.path)) for e in sorted(self._read(), key=lambda e: e.id)]

    def get(self, project_id: str) -> Path:
        for ref in self.list():
            if ref.id == project_id:
                if not ref.exists:
                    raise ProjectNotFound(f"project {project_id!r}: folder {ref.path} no longer "
                                          "contains pipecrate.yaml")
                return ref.path
        raise ProjectNotFound(f"project {project_id!r} is not registered")

    def add(self, folder: str | Path) -> ProjectRef:
        """Register an existing project folder (must contain pipecrate.yaml)."""
        path = self.check_folder(folder)
        if not (path / SPEC_FILENAME).is_file():
            raise FolderError(f"{path} has no {SPEC_FILENAME}")
        project_id = load_spec(path).name
        entries = self._read()
        for entry in entries:
            if entry.id == project_id and Path(entry.path) != path:
                raise FolderError(f"another folder is already registered as {project_id!r}: "
                                  f"{entry.path}")
        entries = [e for e in entries if e.id != project_id and Path(e.path) != path]
        entries.append(_Entry(id=project_id, path=str(path)))
        self._write(entries)
        return ProjectRef(project_id, path)

    def remove(self, project_id: str) -> None:
        entries = self._read()
        remaining = [e for e in entries if e.id != project_id]
        if len(remaining) == len(entries):
            raise ProjectNotFound(f"project {project_id!r} is not registered")
        self._write(remaining)

    def ensure_id_free(self, project_id: str, folder: Path) -> None:
        for ref in self.list():
            if ref.id == project_id and ref.path != folder:
                raise FolderError(f"a project named {project_id!r} already exists at {ref.path}")
