"""Local PipeCrate API (FastAPI). A thin, typed layer over ProjectService.

Security model (local, single user):
- Bind to 127.0.0.1 only (enforced by `pipecrate ui`); Host header must be local, which
  blocks DNS-rebinding attacks.
- Mutating requests must carry the `X-PipeCrate-Client` header. Browsers cannot send a
  custom header cross-origin without a CORS preflight, and no CORS is allowed, so other
  websites cannot drive this API.
- Project folders are chosen by the user but validated by ProjectRegistry (inside the
  allowed roots, no hidden folders); afterwards projects are addressed by ID. No shell input.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from pipecrate import __version__
from pipecrate.api.folders import router as folders_router
from pipecrate.errors import ExitCode, IssueCode, PipeCrateError, SpecError, error
from pipecrate.lockfile import load_lock
from pipecrate.models.module import ID_PATTERN
from pipecrate.models.project import ProjectSpec
from pipecrate.projects import FolderError, ProjectNotFound, ProjectRegistry
from pipecrate.reporting import module_dict, plan_dict, report_dict
from pipecrate.service import ProjectService
from pipecrate.validator import load_spec

CLIENT_HEADER = "x-pipecrate-client"
LOCAL_HOSTS = ["127.0.0.1", "localhost"]
_HTTP_STATUS = {ExitCode.VALIDATION: 422, ExitCode.UNSUPPORTED: 422,
                ExitCode.MISSING_DEPENDENCY: 422, ExitCode.RUNTIME: 502,
                ExitCode.CANCELLED: 409}


class CreateProject(BaseModel):
    name: str = Field(pattern=ID_PATTERN)
    path: str = Field(description="Absolute working folder; created if missing")
    description: str = ""
    modules: list[str] = Field(default_factory=list)
    adoptExisting: bool = Field(
        default=False, description="Allow a non-empty folder (existing files are never "
        "overwritten; clashes show up as conflicts)")


class OpenProject(BaseModel):
    path: str


class SaveSpec(BaseModel):
    spec: dict


class Generate(BaseModel):
    force: bool = False


class Up(BaseModel):
    modules: list[str] = Field(default_factory=list)


class Down(BaseModel):
    removeVolumes: bool = False
    confirm: str = Field(default="", description="Must equal the project ID to delete volumes")


def create_app(registry: ProjectRegistry, service: ProjectService | None = None,
               static_dir: Path | None = None) -> FastAPI:
    service = service or ProjectService()
    app = FastAPI(title="PipeCrate", version=__version__, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.state.registry = registry
    app.include_router(folders_router)

    @app.middleware("http")
    async def require_client_header(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS") and \
                request.url.path.startswith("/api/") and CLIENT_HEADER not in request.headers:
            return JSONResponse({"error": f"missing {CLIENT_HEADER} header"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(PipeCrateError)
    async def pipecrate_error(_: Request, exc: PipeCrateError):
        status = (404 if isinstance(exc, ProjectNotFound) else 400 if isinstance(exc, FolderError)
                  else _HTTP_STATUS.get(exc.exit_code, 400))
        return JSONResponse(status_code=status, content={
            "error": str(exc), "exitCode": int(exc.exit_code),
            "issues": [i.model_dump(mode="json") for i in exc.issues]})

    def project(project_id: str) -> Path:
        return registry.get(project_id)

    def detail(project_id: str) -> dict:
        path = project(project_id)
        spec = load_spec(path)
        return {"id": project_id, "path": str(path),
                "spec": spec.model_dump(mode="json", exclude_none=True),
                "generated": load_lock(path) is not None,
                "validation": report_dict(service.validate(path))}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__,
                "allowedRoots": [str(r) for r in registry.roots]}

    @app.get("/api/modules")
    def modules():
        return [module_dict(m) for m in service.registry]

    @app.get("/api/projects")
    def list_projects():
        rows = []
        for ref in registry.list():
            row = {"id": ref.id, "path": str(ref.path), "description": "", "modules": [],
                   "generated": False, "missing": not ref.exists, "broken": False}
            if ref.exists:
                try:
                    spec = load_spec(ref.path)
                    row.update(description=spec.metadata.description,
                               modules=list(spec.enabled_modules()),
                               generated=load_lock(ref.path) is not None)
                except SpecError:
                    row["broken"] = True
            rows.append(row)
        return rows

    @app.post("/api/projects", status_code=201)
    def create_project(body: CreateProject):
        folder = registry.check_folder(body.path)
        registry.ensure_id_free(body.name, folder)
        info = registry.describe(folder)
        if info.project:
            raise FolderError(f"{folder} already holds project {info.project!r}; open it instead")
        if not info.empty and not body.adoptExisting:
            raise FolderError(f"{folder} is not empty; confirm to use it anyway (existing files "
                              "are never overwritten)")
        folder.mkdir(parents=True, exist_ok=True)
        service.init(folder, body.name, body.modules, body.description)
        registry.add(folder)
        return detail(body.name)

    @app.post("/api/projects/open")
    def open_project(body: OpenProject):
        ref = registry.add(body.path)
        return detail(ref.id)

    @app.delete("/api/projects/{project_id}")
    def forget_project(project_id: str):
        """Remove the project from the list. Files on disk are left untouched."""
        registry.remove(project_id)
        return {"removed": project_id, "filesDeleted": False}

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str):
        return detail(project_id)

    @app.put("/api/projects/{project_id}/spec")
    def save_spec(project_id: str, body: SaveSpec):
        path = project(project_id)
        try:
            spec = ProjectSpec.model_validate(body.spec)
        except ValidationError as exc:
            issues = [error(IssueCode.INVALID_SPEC,
                            f"{'.'.join(map(str, e['loc'])) or '(root)'}: {e['msg']}")
                      for e in exc.errors()]
            raise SpecError("invalid project spec", issues) from exc
        if spec.name != project_id:
            raise SpecError("metadata.name cannot be changed (it is the project ID)")
        service.save_spec(path, spec)
        return detail(project_id)

    @app.post("/api/projects/{project_id}/validate")
    def validate(project_id: str):
        return report_dict(service.validate(project(project_id)))

    @app.post("/api/projects/{project_id}/plan")
    def plan(project_id: str):
        report, plan_ = service.plan(project(project_id))
        return {"validation": report_dict(report),
                "plan": plan_dict(plan_, include_content=True) if plan_ else None}

    @app.post("/api/projects/{project_id}/generate")
    def generate(project_id: str, body: Generate):
        plan_, applied = service.generate(project(project_id), force=body.force)
        return {"plan": plan_dict(plan_), "applied": [c.path for c in applied]}

    @app.post("/api/projects/{project_id}/runtime/up")
    def up(project_id: str, body: Up):
        added = service.up(project(project_id), body.modules or None, wait=True)
        return {"status": [vars(s) for s in service.runtime(project(project_id)).status()],
                "envAdded": added}

    @app.post("/api/projects/{project_id}/runtime/down")
    def down(project_id: str, body: Down):
        if body.removeVolumes and body.confirm != project_id:
            return JSONResponse({"error": "deleting volumes requires confirm == project ID"},
                                status_code=409)
        service.runtime(project(project_id)).down(remove_volumes=body.removeVolumes)
        return {"stopped": True, "volumesRemoved": body.removeVolumes}

    @app.get("/api/projects/{project_id}/runtime/status")
    def status(project_id: str):
        return [vars(s) for s in service.runtime(project(project_id)).status()]

    @app.get("/api/projects/{project_id}/runtime/logs")
    def logs(project_id: str, module: Annotated[str, Query(pattern=ID_PATTERN)],
             tail: Annotated[int, Query(ge=1, le=10_000)] = 200):
        return {"module": module, "logs": service.runtime(project(project_id)).logs(module, tail)}

    if static_dir and (static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="web")
    else:
        @app.get("/")
        def no_ui():
            return JSONResponse({"message": "Web UI not built. Run ./setup.sh (needs Node.js) "
                                            "or use the API at /api/docs."})
    return app
