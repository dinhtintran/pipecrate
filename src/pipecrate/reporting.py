"""JSON-ready views of core results, shared by `--json` CLI output and the local API."""

from __future__ import annotations

from typing import Any

from pipecrate.errors import exit_code_for
from pipecrate.planner import Plan
from pipecrate.registry import RegisteredModule
from pipecrate.resolver import Resolution
from pipecrate.validator import ValidationReport


def resolution_dict(resolution: Resolution) -> dict[str, Any]:
    modules = resolution.ordered()
    return {
        "order": resolution.order,
        "modules": [{"id": m.id, "displayName": m.manifest.metadata.displayName,
                     "category": m.manifest.metadata.category, "explicit": m.explicit,
                     "mode": m.mode, "runtimeKind": m.manifest.spec.runtimeKind.value,
                     "reason": m.reason} for m in modules],
        "edges": [vars(e) for e in resolution.edges],
        "memoryMb": sum(m.manifest.spec.resources.memoryMb for m in modules
                        if m.manifest.spec.resources),
    }


def report_dict(report: ValidationReport) -> dict[str, Any]:
    return {"ok": report.ok, "exitCode": int(exit_code_for(report.issues)),
            "issues": [i.model_dump(mode="json") for i in report.issues],
            **resolution_dict(report.resolution)}


def plan_dict(plan: Plan, include_content: bool = False) -> dict[str, Any]:
    files = []
    for f in plan.files:
        entry = {"path": f.path, "action": f.action.value, "ownership": f.ownership.value}
        if include_content and f.path in plan.desired:
            entry["content"] = plan.desired[f.path].content
        files.append(entry)
    return {"moduleChanges": [vars(m) for m in plan.modules], "fileChanges": files,
            "summary": plan.summary(), "conflicts": [f.path for f in plan.conflicts]}


def module_dict(module: RegisteredModule) -> dict[str, Any]:
    m, spec = module.manifest, module.manifest.spec
    return {
        "id": m.id, "displayName": m.metadata.displayName, "category": m.metadata.category,
        "description": m.metadata.description, "version": m.metadata.version,
        "runtimeKind": spec.runtimeKind.value, "maturity": spec.maturity.value,
        "maturityNote": spec.maturityNote, "modes": spec.modes, "targets": spec.targets,
        "implicitProvider": spec.implicitProvider, "provides": sorted(m.capabilities),
        "dependencies": [d.model_dump(mode="json", by_alias=True, exclude_none=True)
                         for d in spec.dependencies],
        "conflicts": spec.conflicts,
        "ports": [p.model_dump() for p in spec.ports],
        "secrets": [s.name for s in spec.secrets],
        "memoryMb": spec.resources.memoryMb if spec.resources else None,
        "defaults": module.defaults, "schema": module.schema,
    }
