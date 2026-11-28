"""Runtime settings, read once from environment variables (set by the generated Compose file)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.engine import URL

USERNAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,31}$")
DB_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
MIN_SECRET_LENGTH = 16


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class PlatformDb:
    """The platform's own PostgreSQL, offered as a one-click destination.

    The password stays server-side: destinations that use it store no credentials.
    """

    host: str
    port: int
    user: str
    password: str
    databases: tuple[str, ...]


@dataclass(frozen=True)
class Settings:
    database_url: str | URL
    secret_key: str
    admin_user: str
    admin_password: str | None
    session_hours: int = 72
    secure_cookies: bool = False
    web_dir: Path | None = None
    platform_db: PlatformDb | None = None
    max_parallel_runs: int = 2
    timezone: str = "Asia/Ho_Chi_Minh"
    public_url: str = ""

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if env is None else env)
        secret = _required(env, "RUNTIME_SECRET_KEY")
        if len(secret) < MIN_SECRET_LENGTH:
            raise SettingsError(f"RUNTIME_SECRET_KEY must be at least {MIN_SECRET_LENGTH} "
                                "characters")
        admin_user = env.get("RUNTIME_ADMIN_USER", "admin")
        if not USERNAME_RE.match(admin_user):
            raise SettingsError("RUNTIME_ADMIN_USER must be 2-32 characters: a-z, 0-9, _ . -")
        web_dir = env.get("RUNTIME_WEB_DIR")
        return cls(
            database_url=env.get("RUNTIME_DATABASE_URL") or _postgres_url(env),
            secret_key=secret,
            admin_user=admin_user,
            admin_password=env.get("RUNTIME_ADMIN_PASSWORD") or None,
            session_hours=_int(env, "RUNTIME_SESSION_HOURS", 72, 1, 720),
            secure_cookies=env.get("RUNTIME_SECURE_COOKIES", "false").lower() == "true",
            web_dir=Path(web_dir) if web_dir else None,
            platform_db=_platform_db(env),
            max_parallel_runs=_int(env, "RUNTIME_MAX_PARALLEL_RUNS", 2, 1, 16),
            timezone=_timezone(env.get("RUNTIME_TIMEZONE") or "Asia/Ho_Chi_Minh"),
            public_url=_public_url(env.get("RUNTIME_PUBLIC_URL", "")),
        )


def _required(env: dict[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise SettingsError(f"{name} is not set")
    return value


def _int(env: dict[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise SettingsError(f"{name} must be an integer") from exc
    if not low <= value <= high:
        raise SettingsError(f"{name} must be between {low} and {high}")
    return value


def _timezone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise SettingsError(f"RUNTIME_TIMEZONE {name!r} is not a known timezone "
                            "(for example Asia/Ho_Chi_Minh)") from exc
    return name


def _public_url(raw: str) -> str:
    """Address people use to open the app; links in notifications start with it."""
    url = raw.strip().rstrip("/")
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query \
            or parts.fragment:
        raise SettingsError("RUNTIME_PUBLIC_URL must look like https://data.example.com")
    return url


def _platform_db(env: dict[str, str]) -> PlatformDb | None:
    names = [n.strip() for n in env.get("RUNTIME_PLATFORM_DATABASES", "").split(",") if n.strip()]
    if not names or not env.get("RUNTIME_DB_USER") or not env.get("RUNTIME_DB_PASSWORD"):
        return None
    bad = [n for n in names if not DB_NAME_RE.match(n)]
    if bad:
        raise SettingsError(f"RUNTIME_PLATFORM_DATABASES has invalid names: {bad}")
    return PlatformDb(host=env.get("RUNTIME_DB_HOST", "postgres"),
                      port=_int(env, "RUNTIME_DB_PORT", 5432, 1, 65535),
                      user=env["RUNTIME_DB_USER"], password=env["RUNTIME_DB_PASSWORD"],
                      databases=tuple(dict.fromkeys(names)))


def _postgres_url(env: dict[str, str]) -> URL:
    # Built from parts so passwords with special characters need no URL escaping.
    return URL.create(
        "postgresql+psycopg",
        username=_required(env, "RUNTIME_DB_USER"),
        password=_required(env, "RUNTIME_DB_PASSWORD"),
        host=env.get("RUNTIME_DB_HOST", "postgres"),
        port=_int(env, "RUNTIME_DB_PORT", 5432, 1, 65535),
        database=_required(env, "RUNTIME_DB_NAME"),
    )
