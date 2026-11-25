"""Folder browsing for the project-location picker.

Browsers cannot reveal absolute paths, so the UI browses folders through this API. Only
sub-folders inside the allowed roots are listed (no files, no hidden folders), and every
path goes through ProjectRegistry.check_folder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query, Request

from pipecrate.projects import FolderError, ProjectRegistry
from pipecrate.validator import SPEC_FILENAME

router = APIRouter(prefix="/api/folders")
MAX_ENTRIES = 500


def _registry(request: Request) -> ProjectRegistry:
    return request.app.state.registry


@router.get("/browse")
def browse(request: Request, path: Annotated[str | None, Query(max_length=4096)] = None):
    registry = _registry(request)
    roots = registry.roots
    if path:
        resolved = Path(path).expanduser().resolve()
        if resolved in roots:
            current = resolved
        else:
            current = registry.check_folder(path)
            if not current.is_dir():
                raise FolderError(f"{current} does not exist")
    else:
        current = roots[0]

    entries = []
    try:
        children = sorted(current.iterdir(), key=lambda p: p.name.lower())
    except PermissionError as exc:
        raise FolderError(f"cannot read {current}: permission denied") from exc
    for child in children:
        if child.name.startswith(".") or not child.is_dir() or child.is_symlink():
            continue
        try:
            is_project = (child / SPEC_FILENAME).is_file()
        except PermissionError:
            continue
        entries.append({"name": child.name, "path": str(child), "isProject": is_project})
        if len(entries) >= MAX_ENTRIES:
            break

    root = next(r for r in roots if current.is_relative_to(r))
    parent = str(current.parent) if current != root else None
    return {"path": str(current), "parent": parent, "roots": [str(r) for r in roots],
            "isRoot": current == root, "entries": entries,
            "truncated": len(entries) >= MAX_ENTRIES}


@router.get("/check")
def check(request: Request, path: Annotated[str, Query(max_length=4096)]):
    """Live validation of a chosen project folder (does not create anything)."""
    try:
        info = _registry(request).describe(path)
    except FolderError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "path": str(info.path), "exists": info.exists, "empty": info.empty,
            "project": info.project}
