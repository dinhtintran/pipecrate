"""Plan and apply generated files against what is on disk.

Ownership rules:
- managed files are regenerated. If a managed file on disk no longer matches the hash
  recorded in the lock, the user edited it: that is a CONFLICT and it is not overwritten
  unless the caller forces it.
- seed files are written once if absent and never touched again.
- managed files that are no longer generated (e.g. a removed module) are deleted only if
  unmodified; edited ones are kept and reported.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from pipecrate.generator import GeneratedFile, render_project
from pipecrate.io import atomic_write, sha256
from pipecrate.lockfile import LOCK_FILENAME, Lock, build_lock, config_hash, load_lock
from pipecrate.models.module import Ownership
from pipecrate.resolver import Resolution


class Action(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"
    USER_OWNED = "user-owned"  # seed file already present; left alone
    CONFLICT = "conflict"  # managed file edited by the user
    DELETE = "delete"  # no longer generated and unmodified
    KEEP = "keep"  # no longer generated but edited by the user; left alone


@dataclass(frozen=True)
class FileChange:
    path: str
    action: Action
    ownership: Ownership


@dataclass(frozen=True)
class ModuleChange:
    module: str
    change: str  # added | removed | changed | unchanged
    explicit: bool


@dataclass
class Plan:
    project_dir: Path
    resolution: Resolution
    desired: dict[str, GeneratedFile]
    lock: Lock
    previous_lock: Lock | None
    files: list[FileChange] = field(default_factory=list)
    modules: list[ModuleChange] = field(default_factory=list)

    @property
    def conflicts(self) -> list[FileChange]:
        return [f for f in self.files if f.action is Action.CONFLICT]

    @property
    def lock_changed(self) -> bool:
        path = self.project_dir / LOCK_FILENAME
        return not path.is_file() or path.read_text(encoding="utf-8") != self.lock.to_yaml()

    def summary(self) -> dict[str, int]:
        return dict(Counter(f.action.value for f in self.files))


def plan(project_dir: Path, resolution: Resolution) -> Plan:
    """Compute file and module changes. Read-only."""
    desired = render_project(resolution)
    previous = load_lock(project_dir)
    lock = build_lock(resolution, {p: (f.content, f.ownership) for p, f in desired.items()})
    result = Plan(project_dir, resolution, desired, lock, previous)
    locked_files = previous.files if previous else {}

    for path, file in desired.items():
        target = project_dir / path
        if not target.exists():
            action = Action.CREATE
        elif file.ownership is Ownership.SEED:
            action = Action.USER_OWNED
        else:
            on_disk = sha256(target.read_bytes())
            if on_disk == sha256(file.content):
                action = Action.UNCHANGED
            elif path in locked_files and locked_files[path].sha256 == on_disk:
                action = Action.UPDATE
            else:
                action = Action.CONFLICT
        result.files.append(FileChange(path, action, file.ownership))

    for path, locked in sorted(locked_files.items()):
        if path in desired or locked.ownership is not Ownership.MANAGED:
            continue
        target = project_dir / path
        if not target.exists():
            continue
        unmodified = sha256(target.read_bytes()) == locked.sha256
        result.files.append(FileChange(path, Action.DELETE if unmodified else Action.KEEP,
                                       locked.ownership))

    result.modules = _module_changes(resolution, previous)
    return result


def _module_changes(resolution: Resolution, previous: Lock | None) -> list[ModuleChange]:
    before = previous.modules if previous else {}
    changes = []
    for module in resolution.ordered():
        old = before.get(module.id)
        if old is None:
            change = "added"
        elif (old.mode, old.version, old.configHash) != (
                module.mode, module.manifest.metadata.version, config_hash(module.config)):
            change = "changed"
        else:
            change = "unchanged"
        changes.append(ModuleChange(module.id, change, module.explicit))
    for module_id in sorted(set(before) - set(resolution.modules)):
        changes.append(ModuleChange(module_id, "removed", before[module_id].explicit))
    return changes


def apply(plan_: Plan, force: bool = False) -> list[FileChange]:
    """Write the plan to disk. Returns the changes actually applied."""
    applied: list[FileChange] = []
    for change in plan_.files:
        target = plan_.project_dir / change.path
        if change.action in (Action.CREATE, Action.UPDATE) or (
                change.action is Action.CONFLICT and force):
            file = plan_.desired[change.path]
            atomic_write(target, file.content, executable=file.executable)
            applied.append(change)
        elif change.action is Action.DELETE:
            target.unlink()
            applied.append(change)
    if plan_.lock_changed or applied:
        lock = plan_.lock
        if not force:  # keep the recorded hash of files the user edited, so they stay flagged
            for c in plan_.conflicts:
                old = plan_.previous_lock.files.get(c.path) if plan_.previous_lock else None
                if old is not None:
                    lock.files[c.path] = old
                else:
                    lock.files.pop(c.path, None)
        atomic_write(plan_.project_dir / LOCK_FILENAME, lock.to_yaml())
    return applied
