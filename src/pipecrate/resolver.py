"""Capability-based dependency resolution (pure; no I/O).

Input: a project spec and a registry. Output: the set of active modules (explicit plus
implicitly added infrastructure), the dependency edges between them, a deterministic
start order, and any issues that block generation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pipecrate.errors import Issue, IssueCode, Severity, error, warning
from pipecrate.io import deep_merge
from pipecrate.models.module import Maturity, ModuleManifest, RuntimeKind
from pipecrate.models.project import ProjectSpec
from pipecrate.registry import RegisteredModule, Registry


@dataclass(frozen=True)
class Edge:
    consumer: str
    provider: str
    capability: str
    reason: str = ""


@dataclass
class ResolvedModule:
    module: RegisteredModule
    mode: str
    config: dict[str, Any]
    explicit: bool
    reason: str = ""

    @property
    def id(self) -> str:
        return self.module.id

    @property
    def manifest(self) -> ModuleManifest:
        return self.module.manifest


@dataclass
class Resolution:
    spec: ProjectSpec
    modules: dict[str, ResolvedModule] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.severity is Severity.ERROR for i in self.issues)

    def explicit(self) -> list[ResolvedModule]:
        return [m for m in self.ordered() if m.explicit]

    def implicit(self) -> list[ResolvedModule]:
        return [m for m in self.ordered() if not m.explicit]

    def ordered(self) -> list[ResolvedModule]:
        ids = self.order or sorted(self.modules)
        return [self.modules[i] for i in ids if i in self.modules]

    def providers(self) -> dict[str, str]:
        """Capability -> provider module ID, for capabilities actually consumed."""
        return {e.capability: e.provider for e in self.edges}


def resolve(spec: ProjectSpec, registry: Registry) -> Resolution:
    result = Resolution(spec=spec)
    target = spec.spec.deployment.target

    for module_id, selection in spec.enabled_modules().items():
        if module_id not in registry:
            result.issues.append(error(
                IssueCode.UNKNOWN_MODULE, f"unknown module {module_id!r}", module=module_id,
                hint=f"available modules: {', '.join(registry.ids()) or '(none)'}",
            ))
            continue
        module = registry.get(module_id)
        mode = selection.mode or module.manifest.default_mode
        config = deep_merge(module.defaults, selection.config)
        _activate(result, module, mode, config, explicit=True, target=target)

    _resolve_dependencies(result, registry, target)
    _check_conflicts(result)
    result.order = _topological_order(result)
    return result


def _activate(result: Resolution, module: RegisteredModule, mode: str, config: dict[str, Any],
              *, explicit: bool, target: str, reason: str = "") -> None:
    manifest = module.manifest
    spec = manifest.spec
    result.modules[module.id] = ResolvedModule(module, mode, config, explicit, reason)

    if spec.maturity is Maturity.UNSUPPORTED:
        result.issues.append(error(
            IssueCode.UNSUPPORTED_MODULE, f"{manifest.metadata.displayName} is not supported yet",
            module=module.id, hint=spec.maturityNote or None,
        ))
    elif spec.maturity is Maturity.EXPERIMENTAL:
        result.issues.append(warning(
            IssueCode.EXPERIMENTAL,
            f"{manifest.metadata.displayName} is experimental (not runtime-verified)",
            module=module.id, hint=spec.maturityNote or None,
        ))
    if mode not in spec.modes:
        result.issues.append(error(
            IssueCode.UNSUPPORTED_MODE, f"mode {mode!r} is not supported", module=module.id,
            hint=f"supported modes: {', '.join(spec.modes)}",
        ))
    needs_target = spec.runtimeKind in (RuntimeKind.SERVICE, RuntimeKind.JOB)
    if needs_target and target not in spec.targets:
        result.issues.append(error(
            IssueCode.UNSUPPORTED_TARGET, f"deployment target {target!r} is not supported",
            module=module.id, hint=f"supported targets: {', '.join(spec.targets) or '(none)'}",
        ))


def _resolve_dependencies(result: Resolution, registry: Registry, target: str) -> None:
    queue = list(result.modules)
    queued = set(queue)
    while queue:
        consumer = result.modules[queue.pop(0)]
        for dep in consumer.manifest.spec.dependencies:
            if dep.when and not dep.when.evaluate(consumer.mode, consumer.config):
                continue
            provider_id = _find_provider(result, registry, consumer.id, dep.capability, target)
            if provider_id is None:
                continue
            result.edges.append(Edge(consumer.id, provider_id, dep.capability, dep.reason))
            if provider_id not in queued:  # implicit provider just activated: resolve its deps
                queued.add(provider_id)
                queue.append(provider_id)


def _find_provider(result: Resolution, registry: Registry, consumer: str, capability: str,
                   target: str) -> str | None:
    active = sorted(m.id for m in result.modules.values() if capability in m.manifest.capabilities
                    and m.id != consumer)
    if len(active) == 1:
        return active[0]
    if len(active) > 1:
        result.issues.append(error(
            IssueCode.AMBIGUOUS_PROVIDER,
            f"capability {capability!r} is provided by several enabled modules: "
            f"{', '.join(active)}",
            module=consumer, hint="disable all but one provider",
        ))
        return None

    candidates = [m for m in registry.providers_of(capability) if m.id != consumer]
    implicit = [m for m in candidates if m.manifest.spec.implicitProvider]
    if len(implicit) == 1:
        provider = implicit[0]
        _activate(result, provider, provider.manifest.default_mode, dict(provider.defaults),
                  explicit=False, target=target,
                  reason=f"required by {consumer} for {capability}")
        return provider.id
    if candidates:
        result.issues.append(error(
            IssueCode.MISSING_DEPENDENCY,
            f"requires capability {capability!r} but no enabled module provides it",
            module=consumer,
            hint=f"enable one of: {', '.join(sorted(m.id for m in candidates))}",
        ))
    else:
        result.issues.append(error(
            IssueCode.NO_PROVIDER,
            f"requires capability {capability!r}, which no registered module provides yet",
            module=consumer, hint="disable the option that needs it, or add a provider module",
        ))
    return None


def _check_conflicts(result: Resolution) -> None:
    seen: set[frozenset[str]] = set()
    for module in result.ordered():
        for other in module.manifest.spec.conflicts:
            pair = frozenset({module.id, other})
            if other in result.modules and pair not in seen:
                seen.add(pair)
                result.issues.append(error(
                    IssueCode.CONFLICT, f"conflicts with {other!r}", module=module.id,
                    hint=f"enable only one of {module.id} and {other}",
                ))


def _topological_order(result: Resolution) -> list[str]:
    """Providers before consumers; ties broken alphabetically for determinism."""
    deps: dict[str, set[str]] = {m: set() for m in result.modules}
    for edge in result.edges:
        deps[edge.consumer].add(edge.provider)
    order: list[str] = []
    ready = sorted(m for m, d in deps.items() if not d)
    while ready:
        current = ready.pop(0)
        order.append(current)
        for module, needed in deps.items():
            if current in needed:
                needed.discard(current)
                if not needed and module not in order and module not in ready:
                    ready.append(module)
        ready.sort()
    remaining = sorted(set(deps) - set(order))
    if remaining:
        result.issues.append(error(
            IssueCode.CYCLE, f"dependency cycle between modules: {', '.join(remaining)}",
        ))
        order.extend(remaining)
    return order
