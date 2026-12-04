"""HTTP API and web UI of PipeCrate.

Security model (the app may run on a server reachable by other people):
- Every /api route except health and login needs a signed-in session (HttpOnly cookie).
- Mutating /api requests need the X-PipeCrate-Client header. Browsers cannot send it
  cross-site without a CORS preflight, and none is allowed, so other sites cannot act
  on a signed-in user's behalf. The session cookie is also SameSite=Strict.
"""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from pipecrate import __version__, auth
from pipecrate.db import Database, User
from pipecrate.deps import COOKIE, CurrentUser
from pipecrate.destinations.lakehouse import ensure_default as ensure_default_lakehouse
from pipecrate.kernels import Kernels
from pipecrate.notifier import Notifier
from pipecrate.routes import (
    channels,
    connections,
    dashboards,
    notebooks,
    runs,
    sql,
    transformations,
    users,
)
from pipecrate.routes.connectors import CHANNELS, DESTINATIONS, SOURCES, make_router
from pipecrate.runner import Runner
from pipecrate.security import Vault
from pipecrate.settings import Settings

CLIENT_HEADER = "x-pipecrate-client"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; frame-ancestors 'none'",
}


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePassword(BaseModel):
    current: str = Field(min_length=1, max_length=256)
    new: str = Field(min_length=1, max_length=256)


def user_view(user: User) -> dict:
    return {"username": user.username, "role": user.role, "isAdmin": user.is_admin,
            "mustChangePassword": user.must_change_password,
            "passwordChangedAt": user.password_changed_at.isoformat()}


def create_app(settings: Settings, database: Database | None = None,
               throttle: auth.LoginThrottle | None = None,
               runner: Runner | None = None, kernels: Kernels | None = None) -> FastAPI:
    db = database or Database(settings.database_url)
    throttle = throttle or auth.LoginThrottle()
    runner = runner or Runner(settings, db, max_parallel=settings.max_parallel_runs,
                              notifier=Notifier(settings, db))
    kernels = kernels or Kernels(settings.notebooks)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # Runs start only in a served app (not in plain TestClient use without `with`).
        ensure_default_lakehouse(db, settings)
        # The SQL editor and notebooks need the catalog's warehouse before any load ran.
        await asyncio.to_thread(_prepare_lakehouse, settings)
        # Kernels of an earlier app process cannot use sql() any more: their tokens are gone.
        await asyncio.to_thread(kernels.reset)
        runner.start()
        try:
            yield
        finally:
            runner.stop()

    app = FastAPI(title="PipeCrate", version=__version__, docs_url=None,
                  redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.db = db
    app.state.settings = settings
    app.state.vault = Vault(settings.secret_key)
    app.state.runner = runner
    app.state.kernels = kernels
    app.state.notifier = runner.notifier or Notifier(settings, db)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        is_api = request.url.path.startswith("/api/")
        if is_api and request.method not in SAFE_METHODS and CLIENT_HEADER not in request.headers:
            response = JSONResponse({"detail": "missing X-PipeCrate-Client header"}, 403)
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if is_api:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        ok = db.ping()
        return JSONResponse({"status": "ok" if ok else "degraded", "version": __version__,
                             "database": ok}, 200 if ok else 503)

    @app.post("/api/auth/login")
    def login(body: Login, request: Request, response: Response):
        client = request.client.host if request.client else "unknown"
        username = body.username.strip().lower()
        wait = throttle.retry_after(client, username)
        if wait:
            raise HTTPException(429, f"Too many failed sign-ins. Try again in {wait} seconds.",
                                headers={"Retry-After": str(wait)})
        with db.session() as session:
            user = auth.authenticate(session, username, body.password)
            if user is None:
                throttle.failed(client, username)
                raise HTTPException(401, "Wrong username or password.")
            token = auth.create_session(session, user, settings.session_hours)
            view = user_view(user)
        throttle.succeeded(client, username)
        response.set_cookie(COOKIE, token, max_age=settings.session_hours * 3600, httponly=True,
                            samesite="strict", secure=settings.secure_cookies, path="/")
        return view

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        with db.session() as session:
            auth.revoke(session, request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        response.status_code = 204
        return response

    @app.get("/api/auth/me")
    def me(user: CurrentUser):
        return user_view(user)

    @app.post("/api/auth/password")
    def change_password(body: ChangePassword, request: Request, user: CurrentUser):
        with db.session() as session:
            fresh = session.get(User, user.id, with_for_update=True)
            if fresh is None:
                raise HTTPException(401, "Sign in to continue.")
            try:
                auth.change_password(session, fresh, body.current, body.new,
                                     keep_token=request.cookies.get(COOKIE))
            except auth.AuthError as exc:
                raise HTTPException(400, str(exc)) from exc
            return user_view(fresh)

    app.include_router(make_router(SOURCES))
    app.include_router(make_router(DESTINATIONS))
    app.include_router(make_router(CHANNELS))
    app.include_router(connections.router)
    app.include_router(runs.router)
    app.include_router(channels.router)
    app.include_router(sql.router)
    app.include_router(notebooks.router)
    app.include_router(notebooks.kernel_router)
    app.include_router(transformations.router)
    app.include_router(dashboards.router)
    app.include_router(users.router)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def api_not_found(path: str):
        raise HTTPException(404, "Not found.")

    _mount_ui(app, settings.web_dir)
    return app


def _prepare_lakehouse(settings: Settings) -> None:
    if settings.lakehouse is None:
        return
    from pipecrate.lakehouse import ensure_warehouse

    try:
        ensure_warehouse(settings.lakehouse)
    except Exception:  # noqa: BLE001 - loads retry it; the app must still start
        logging.getLogger(__name__).warning("Could not prepare the lakehouse catalog",
                                            exc_info=True)


def _mount_ui(app: FastAPI, web_dir: Path | None) -> None:
    root = web_dir.resolve() if web_dir and (web_dir / "index.html").is_file() else None

    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str):
        # Every other path is a page of the app (/connections/5), answered with index.html;
        # an unknown API path is an error, not a page.
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found.")
        if root is None:
            return HTMLResponse("<h1>PipeCrate</h1><p>The web UI is not built. "
                                "The API is available under /api.</p>")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") \
                else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
