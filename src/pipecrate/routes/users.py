"""People who can sign in, and their roles (admins only).

An admin adds a user with a role; the app makes a temporary password that the admin passes
on, shown once. At the first sign-in the user must choose their own password. Changing a
role, resetting a password or deleting a user signs that user out everywhere. There is always
at least one admin, and nobody can delete their own account.
"""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from pipecrate import auth
from pipecrate.db import User
from pipecrate.deps import AppKernels, CurrentUser, Db, require

router = APIRouter(prefix="/api", dependencies=[Depends(require("admin"))])
Role = Literal["viewer", "editor", "admin"]


class UserIn(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    role: Role


class RoleIn(BaseModel):
    role: Role


def user_row(user: User) -> dict:
    return {"id": user.id, "username": user.username, "role": user.role,
            "mustChangePassword": user.must_change_password,
            "createdAt": user.created_at.isoformat(),
            "passwordChangedAt": user.password_changed_at.isoformat()}


def _get(session, user_id: int) -> User:
    user = session.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(404, "User not found.")
    return user


def _lock_admins(session) -> list[int]:
    # Serialize removals from the admin set so two admins cannot both be the last to leave.
    return list(session.scalars(select(User.id).where(User.role == "admin")
                                .order_by(User.id).with_for_update()))


def _keep_an_admin(admins: list[int], user: User) -> None:
    if user.role == "admin" and len(admins) <= 1:
        raise HTTPException(409, "This is the only admin. Make someone else an admin first.")


@router.get("/users")
def list_users(db: Db):
    with db.session() as session:
        return [user_row(u) for u in session.scalars(select(User).order_by(User.username))]


@router.post("/users", status_code=201)
def add_user(body: UserIn, db: Db):
    username = body.username.strip().lower()
    if not auth.valid_username(username):
        raise HTTPException(422, {"message": "Use 2 to 32 lowercase letters, digits, dots, "
                                             "dashes or underscores, starting with a letter.",
                                  "fields": {"username": "Not a valid username."}})
    with db.session() as session:
        user = User(username=username, role=body.role)
        password = auth.give_temporary_password(session, user)
        session.add(user)
        try:
            session.flush()
        except IntegrityError as exc:
            raise HTTPException(409, {"message": "That username is already used.",
                                      "fields": {"username": "Already used."}}) from exc
        return {"user": user_row(user), "temporaryPassword": password}


@router.put("/users/{user_id}")
def change_role(user_id: int, body: RoleIn, db: Db, kernels: AppKernels):
    stop_python = False
    with db.session() as session:
        admins = _lock_admins(session)
        user = _get(session, user_id)
        if user.role != body.role:
            if body.role != "admin":
                _keep_an_admin(admins, user)
            stop_python = auth.has_role(user, "editor") and body.role == "viewer"
            user.role = body.role
            auth.sign_out_everywhere(session, user)  # their next sign-in gets the new role
        view = user_row(user)
    if stop_python:
        kernels.revoke_user(user_id)
    return view


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, db: Db, me: CurrentUser, kernels: AppKernels):
    with db.session() as session:
        user = _get(session, user_id)
        if user.id == me.id:
            raise HTTPException(409, "Change your own password on the Account page.")
        password = auth.give_temporary_password(session, user)
        view = user_row(user)
    kernels.revoke_user(user_id)
    return {"user": view, "temporaryPassword": password}


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, db: Db, me: CurrentUser, kernels: AppKernels):
    if user_id == me.id:
        raise HTTPException(409, "You cannot delete your own account.")
    with db.session() as session:
        admins = _lock_admins(session)
        user = _get(session, user_id)
        _keep_an_admin(admins, user)
        auth.sign_out_everywhere(session, user)
        session.delete(user)
    kernels.revoke_user(user_id)
    return Response(status_code=204)
