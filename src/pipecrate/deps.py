"""FastAPI dependencies shared by the route modules."""

# No `from __future__ import annotations`: FastAPI resolves these annotations at runtime.
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from pipecrate import auth
from pipecrate.db import Database, User
from pipecrate.kernels import Kernels
from pipecrate.runner import Runner
from pipecrate.security import Vault
from pipecrate.settings import Settings

COOKIE = "pipecrate_session"


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_vault(request: Request) -> Vault:
    return request.app.state.vault


def get_runner(request: Request):
    return request.app.state.runner


def get_kernels(request: Request) -> Kernels:
    return request.app.state.kernels


def current_user(request: Request) -> User:
    with get_db(request).session() as session:
        user = auth.user_for_token(session, request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
Db = Annotated[Database, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
AppVault = Annotated[Vault, Depends(get_vault)]
AppRunner = Annotated[Runner, Depends(get_runner)]
AppKernels = Annotated[Kernels, Depends(get_kernels)]
