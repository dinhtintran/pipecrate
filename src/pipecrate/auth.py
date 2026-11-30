"""Users, login sessions and login throttling."""

from __future__ import annotations

import logging
import secrets
import time
from collections import deque
from datetime import timedelta
from threading import Lock

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pipecrate.db import AuthSession, User, utcnow
from pipecrate.security import (
    hash_password,
    new_session_token,
    password_problem,
    token_digest,
    verify_password,
)
from pipecrate.settings import USERNAME_RE, Settings

log = logging.getLogger("pipecrate.auth")
# Verified when the username does not exist, so both cases take about the same time.
_DUMMY_HASH = hash_password("pipecrate-dummy-password")


class AuthError(ValueError):
    pass


def authenticate(db: Session, username: str, password: str) -> User | None:
    username = username.strip().lower()
    user = db.scalar(select(User).where(User.username == username).with_for_update())
    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None
    return user if verify_password(password, user.password_hash) else None


def create_session(db: Session, user: User, hours: int) -> str:
    token = new_session_token()
    now = utcnow()
    db.add(AuthSession(id=token_digest(token), user_id=user.id, created_at=now,
                       expires_at=now + timedelta(hours=hours)))
    db.execute(delete(AuthSession).where(AuthSession.expires_at < now))
    return token


def user_for_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    session = db.get(AuthSession, token_digest(token))
    if session is None:
        return None
    if session.expires_at <= utcnow():
        db.delete(session)
        return None
    return db.get(User, session.user_id)


def revoke(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.id == token_digest(token)))


def change_password(db: Session, user: User, current: str, new: str,
                    keep_token: str | None) -> None:
    """Change a password and sign out every other session of that user."""
    if not verify_password(current, user.password_hash):
        raise AuthError("Current password is incorrect.")
    if new == current:
        raise AuthError("Choose a password different from the current one.")
    _set_password(user, new)
    user.must_change_password = False
    keep = token_digest(keep_token) if keep_token else ""
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id,
                                         AuthSession.id != keep))


def reset_password(db: Session, username: str, new: str) -> None:
    """Recovery path (CLI inside the container): set a password and sign out everywhere."""
    user = db.scalar(select(User).where(User.username == username).with_for_update())
    if user is None:
        raise AuthError(f"No user named {username!r}.")
    _set_password(user, new)
    user.must_change_password = False
    sign_out_everywhere(db, user)


ROLES = ("viewer", "editor", "admin")  # each role can do everything the ones before it can


def has_role(user: User, needed: str) -> bool:
    return ROLES.index(user.role) >= ROLES.index(needed) if user.role in ROLES else False


def temporary_password() -> str:
    """A password an admin passes on; the user must replace it at the first sign-in."""
    return "-".join(secrets.token_urlsafe(6) for _ in range(3))


def give_temporary_password(db: Session, user: User) -> str:
    password = temporary_password()
    _set_password(user, password)
    user.must_change_password = True
    if user.id is not None:
        sign_out_everywhere(db, user)
    return password


def sign_out_everywhere(db: Session, user: User) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))


def ensure_admin(db: Session, settings: Settings) -> bool:
    """Create the first admin from the environment when no user exists yet.

    Only the first start uses RUNTIME_ADMIN_PASSWORD; changing it later has no effect
    (use `pipecrate reset-password`). Returns True when an admin was created.
    """
    if db.scalar(select(func.count()).select_from(User)):
        return False
    if not settings.admin_password:
        log.warning("no users exist and RUNTIME_ADMIN_PASSWORD is empty; nobody can sign in")
        return False
    problem = password_problem(settings.admin_password)
    if problem:
        raise AuthError(f"RUNTIME_ADMIN_PASSWORD is not acceptable: {problem}")
    user = User(username=settings.admin_user, role="admin")
    _set_password(user, settings.admin_password)
    db.add(user)
    log.info("created admin user %r", settings.admin_user)
    return True


def _set_password(user: User, password: str) -> None:
    problem = password_problem(password)
    if problem:
        raise AuthError(problem)
    user.password_hash = hash_password(password)
    user.password_changed_at = utcnow()


def valid_username(username: str) -> bool:
    return bool(USERNAME_RE.match(username))


class LoginThrottle:
    """In-memory limit on failed logins, per client address and per address+username."""

    def __init__(self, per_user: int = 5, per_client: int = 20, window: float = 900.0,
                 clock=time.monotonic):
        self._limits = {"user": per_user, "client": per_client}
        self._window = window
        self._clock = clock
        self._failures: dict[tuple[str, str], deque[float]] = {}
        self._lock = Lock()

    def retry_after(self, client: str, username: str) -> int:
        """Seconds until another attempt is allowed (0 = allowed now)."""
        with self._lock:
            waits = [self._wait(key, limit) for key, limit in self._keys(client, username)]
        return max(waits)

    def failed(self, client: str, username: str) -> None:
        now = self._clock()
        with self._lock:
            for key, _ in self._keys(client, username):
                self._failures.setdefault(key, deque()).append(now)

    def succeeded(self, client: str, username: str) -> None:
        with self._lock:
            self._failures.pop(("user", f"{client}|{username}"), None)

    def _keys(self, client: str, username: str):
        return [(("user", f"{client}|{username}"), self._limits["user"]),
                (("client", client), self._limits["client"])]

    def _wait(self, key: tuple[str, str], limit: int) -> int:
        events = self._failures.get(key)
        if not events:
            return 0
        cutoff = self._clock() - self._window
        while events and events[0] <= cutoff:
            events.popleft()
        if len(events) < limit:
            return 0
        return max(1, int(events[0] + self._window - self._clock()) + 1)
