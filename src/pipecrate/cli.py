"""`pipecrate` command-line interface. A thin layer over ProjectService."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from pipecrate import __version__
from pipecrate.errors import ExitCode, Issue, PipeCrateError, Severity, exit_code_for
from pipecrate.planner import Action, Plan
from pipecrate.registry import Registry
from pipecrate.reporting import resolution_dict
from pipecrate.resolver import Resolution
from pipecrate.service import ProjectService

app = typer.Typer(help="PipeCrate: pick your stack, ship your data platform.",
                  no_args_is_help=True, add_completion=False)
modules_app = typer.Typer(help="Inspect the module catalog.", no_args_is_help=True)
app.add_typer(modules_app, name="modules")

ProjectOpt = Annotated[Path, typer.Option("--project", "-p", help="Project directory.",
                                          file_okay=False, resolve_path=True)]
JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]
_COLORS = {Severity.ERROR: "red", Severity.WARNING: "yellow", Severity.INFO: "blue"}
_ACTION_MARK = {Action.CREATE: "+", Action.UPDATE: "~", Action.DELETE: "-", Action.CONFLICT: "!",
                Action.KEEP: "?", Action.USER_OWNED: "=", Action.UNCHANGED: " "}


def _service() -> ProjectService:
    return ProjectService(Registry.load())


def _fail(exc: PipeCrateError) -> typer.Exit:
    typer.secho(f"error: {exc}", fg="red", err=True)
    for issue in exc.issues:
        _print_issue(issue, err=True)
    return typer.Exit(int(exc.exit_code))


def _print_issue(issue: Issue, err: bool = False) -> None:
    typer.secho(f"  {issue}", fg=_COLORS[issue.severity], err=err)


def _emit_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, default=str))


def _print_resolution(resolution: Resolution) -> None:
    typer.secho(f"Project {resolution.spec.name} (target: "
                f"{resolution.spec.spec.deployment.target})", bold=True)
    for title, group in (("Selected", resolution.explicit()), ("Added automatically",
                                                                resolution.implicit())):
        if group:
            typer.echo(f"{title}:")
        for m in group:
            note = f" - {m.reason}" if m.reason else ""
            typer.echo(f"  {m.id:<18} {m.manifest.spec.runtimeKind.value:<8} mode={m.mode}{note}")
    for e in resolution.edges:
        typer.echo(f"  {e.consumer} -> {e.provider} ({e.capability})")
    memory = sum(m.manifest.spec.resources.memoryMb for m in resolution.ordered()
                 if m.manifest.spec.resources)
    if memory:
        typer.echo(f"Estimated dev memory: ~{memory / 1024:.1f} GB (rough estimate)")


@app.command()
def version() -> None:
    """Print the PipeCrate version."""
    typer.echo(__version__)


@modules_app.command("list")
def modules_list(as_json: JsonOpt = False) -> None:
    """List available modules."""
    registry = Registry.load()
    rows = [{"id": m.id, "name": m.manifest.metadata.displayName,
             "category": m.manifest.metadata.category, "version": m.manifest.metadata.version,
             "runtimeKind": m.manifest.spec.runtimeKind.value,
             "maturity": m.manifest.spec.maturity.value,
             "provides": sorted(m.manifest.capabilities)} for m in registry]
    if as_json:
        return _emit_json(rows)
    for r in rows:
        typer.echo(f"{r['id']:<18} {r['category']:<14} {r['runtimeKind']:<8} {r['maturity']:<13} "
                   f"{r['name']} {r['version']}")


@app.command()
def init(name: Annotated[str, typer.Argument(help="Project ID (kebab-case).")],
         module: Annotated[list[str], typer.Option("--module", "-m", help="Module to enable.")],
         directory: Annotated[Path | None, typer.Option("--dir", help="Target directory "
                                                        "(default: ./<name>).")] = None,
         description: str = "") -> None:
    """Create a new project directory with a pipecrate.yaml."""
    target = (directory or Path.cwd() / name).resolve()
    target.mkdir(parents=True, exist_ok=True)
    try:
        _service().init(target, name, module, description)
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    typer.echo(f"Created {target / 'pipecrate.yaml'}\nNext: pipecrate plan -p {target}")
    _try_register(target)


def _try_register(target: Path) -> None:
    """Show CLI-created projects in the UI too; folders outside allowed roots are skipped."""
    from pipecrate.projects import ProjectRegistry

    try:
        ProjectRegistry().add(target)
    except PipeCrateError as exc:
        typer.secho(f"note: not added to the UI project list ({exc})", fg="yellow")


@app.command()
def validate(project: ProjectOpt = Path("."), as_json: JsonOpt = False,
             compose: Annotated[bool, typer.Option(help="Also run `docker compose config` on "
                                                   "the generated project.")] = False) -> None:
    """Validate pipecrate.yaml and resolve dependencies (read-only)."""
    service = _service()
    try:
        report = service.validate(project)
        if compose and report.ok:
            service.runtime(project).validate()
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    code = exit_code_for(report.issues)
    if as_json:
        _emit_json({"ok": report.ok, "exitCode": int(code),
                    "issues": [i.model_dump(mode="json") for i in report.issues],
                    **resolution_dict(report.resolution)})
        raise typer.Exit(int(code))
    _print_resolution(report.resolution)
    for issue in report.issues:
        _print_issue(issue)
    typer.secho("Valid." if report.ok else "Invalid.", fg="green" if report.ok else "red")
    raise typer.Exit(int(code))


def _print_plan(plan_: Plan, verbose: bool) -> None:
    typer.echo("Module changes:")
    for m in plan_.modules:
        typer.echo(f"  {m.change:<9} {m.module}{'' if m.explicit else ' (implicit)'}")
    typer.echo("File changes:")
    for f in plan_.files:
        if f.action is Action.UNCHANGED and not verbose:
            continue
        typer.echo(f"  {_ACTION_MARK[f.action]} {f.action.value:<10} {f.path}")
    typer.echo("Summary: " + ", ".join(f"{k}={v}" for k, v in sorted(plan_.summary().items())))
    if plan_.conflicts:
        typer.secho("Conflicting files were edited by hand and will not be overwritten "
                    "(use --force to overwrite).", fg="yellow")


@app.command()
def plan(project: ProjectOpt = Path("."), as_json: JsonOpt = False,
         verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    """Preview module and file changes without writing anything."""
    try:
        report, plan_ = _service().plan(project)
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    if as_json:
        _emit_json({"ok": plan_ is not None,
                    "issues": [i.model_dump(mode="json") for i in report.issues],
                    **resolution_dict(report.resolution),
                    "moduleChanges": [vars(m) for m in plan_.modules] if plan_ else [],
                    "fileChanges": [{"path": f.path, "action": f.action.value,
                                     "ownership": f.ownership.value} for f in plan_.files]
                    if plan_ else []})
        raise typer.Exit(int(exit_code_for(report.issues)))
    _print_resolution(report.resolution)
    for issue in report.issues:
        _print_issue(issue)
    if plan_ is None:
        raise typer.Exit(int(exit_code_for(report.issues)))
    _print_plan(plan_, verbose)


@app.command()
def generate(project: ProjectOpt = Path("."),
             force: Annotated[bool, typer.Option(
                 help="Overwrite hand-edited managed files.")] = False,
             yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip confirmation.")] = False
             ) -> None:
    """Write the generated project files. Does not touch running infrastructure."""
    if force and not yes and not typer.confirm("Overwrite hand-edited generated files?"):
        raise typer.Exit(int(ExitCode.CANCELLED))
    try:
        plan_, applied = _service().generate(project, force=force)
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    for issue in plan_.resolution.issues:
        _print_issue(issue)
    _print_plan(plan_, verbose=False)
    typer.secho(f"Applied {len(applied)} file change(s) in {project}", fg="green")


def _runtime(project: Path):
    try:
        return _service().runtime(project)
    except PipeCrateError as exc:
        raise _fail(exc) from exc


def _run(action) -> None:
    try:
        action()
    except PipeCrateError as exc:
        raise _fail(exc) from exc


def _start(project: Path, modules: list[str] | None, wait: bool) -> None:
    """Complete .env with new modules' generated secrets, then start."""
    try:
        added = _service().up(project, modules, wait=wait)
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    if added:
        typer.secho(f"Added to .env (generated values): {', '.join(added)}", fg="yellow")


@app.command()
def up(modules: Annotated[list[str] | None, typer.Argument(help="Modules (default: all).")] = None,
       project: ProjectOpt = Path("."),
       wait: Annotated[bool, typer.Option(help="Wait for health checks.")] = True) -> None:
    """Start the generated stack, or selected modules (plus what they depend on)."""
    _start(project, modules or None, wait)
    typer.secho("Started " + (", ".join(modules) if modules else "all services") + ".", fg="green")


@app.command()
def deploy(module: Annotated[str | None, typer.Argument()] = None,
           all_: Annotated[bool, typer.Option("--all", help="Deploy every module.")] = False,
           project: ProjectOpt = Path(".")) -> None:
    """Create or update one module (and its dependencies), or the whole stack."""
    if bool(module) == all_:
        typer.secho("error: pass a module name or --all", fg="red", err=True)
        raise typer.Exit(int(ExitCode.VALIDATION))
    _start(project, [module] if module else None, wait=True)
    typer.secho(f"Deployed {module or 'all modules'}.", fg="green")


@app.command()
def down(project: ProjectOpt = Path("."),
         volumes: Annotated[bool, typer.Option(help="Also DELETE data volumes.")] = False,
         yes: Annotated[bool, typer.Option("--yes", "-y")] = False) -> None:
    """Stop the stack. Data volumes are preserved unless --volumes is given."""
    if volumes and not yes and not typer.confirm("This permanently deletes all data volumes. "
                                                 "Continue?"):
        raise typer.Exit(int(ExitCode.CANCELLED))
    adapter = _runtime(project)
    _run(lambda: adapter.down(remove_volumes=volumes))
    typer.secho("Stopped." + (" Volumes deleted." if volumes else " Data volumes kept."),
                fg="green")


@app.command()
def status(project: ProjectOpt = Path("."), as_json: JsonOpt = False) -> None:
    """Show observed runtime state per module and service."""
    adapter = _runtime(project)
    rows: list = []
    _run(lambda: rows.extend(adapter.status()))
    if as_json:
        return _emit_json([vars(r) for r in rows])
    for r in rows:
        health = f" ({r.health})" if r.health else ""
        typer.echo(f"{r.module:<14} {r.service:<18} {r.state}{health}  {r.ports}")


@app.command()
def logs(module: str, project: ProjectOpt = Path("."),
         tail: Annotated[int, typer.Option(min=1, max=10_000)] = 200) -> None:
    """Show recent logs for a module (known secrets are masked)."""
    adapter = _runtime(project)
    out: list[str] = []
    _run(lambda: out.append(adapter.logs(module, tail=tail)))
    typer.echo(out[0], nl=False)


@app.command()
def ui(port: Annotated[int, typer.Option(min=1024, max=65535)] = 8090) -> None:
    """Start the local web UI and API on 127.0.0.1 (never on a public interface)."""
    import uvicorn

    from pipecrate.api import create_app
    from pipecrate.io import FACTORY_ROOT
    from pipecrate.projects import ProjectRegistry

    registry = ProjectRegistry()
    web = FACTORY_ROOT / "apps" / "web" / "dist"
    application = create_app(registry, _service(), static_dir=web)
    typer.echo(f"PipeCrate UI: http://127.0.0.1:{port}")
    typer.echo(f"Project folders allowed under: {', '.join(map(str, registry.roots))}")
    if not (web / "index.html").is_file():
        typer.secho("Web UI not built; serving the API only (run ./setup.sh to build it).",
                    fg="yellow")
    uvicorn.run(application, host="127.0.0.1", port=port, log_level="warning")


@app.command("open")
def open_project(project: Annotated[Path, typer.Argument(file_okay=False, resolve_path=True)]
                 ) -> None:
    """Add an existing project folder to the list managed by PipeCrate (UI and CLI)."""
    from pipecrate.projects import ProjectRegistry

    try:
        ref = ProjectRegistry().add(project)
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    typer.echo(f"Registered {ref.id} -> {ref.path}")


@app.command("projects")
def list_projects(as_json: JsonOpt = False) -> None:
    """List project folders managed by PipeCrate."""
    from pipecrate.projects import ProjectRegistry

    refs = ProjectRegistry().list()
    if as_json:
        return _emit_json([{"id": r.id, "path": str(r.path), "exists": r.exists} for r in refs])
    for r in refs:
        typer.echo(f"{r.id:<28} {r.path}{'' if r.exists else '  (missing)'}")


@app.command("forget")
def forget_project(project_id: str) -> None:
    """Remove a project from the managed list. Its files are not touched."""
    from pipecrate.projects import ProjectRegistry

    try:
        ProjectRegistry().remove(project_id)
    except PipeCrateError as exc:
        raise _fail(exc) from exc
    typer.echo(f"Forgot {project_id} (files left in place).")


if __name__ == "__main__":
    app()
