"""Settings, read once from environment variables (set by deploy/compose.yaml)."""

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
class Lakehouse:
    """The shared lakehouse: Iceberg tables in S3 storage, a REST catalog, and Trino.

    All parts run inside the platform; the app reaches them on the internal network.
    """

    catalog_url: str  # Lakekeeper base URL; the Iceberg REST API is at /catalog
    warehouse: str  # warehouse name in the catalog
    bucket: str
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_region: str
    trino_url: str
    # Days of old table versions kept (time travel); upkeep removes older ones.
    # Trino refuses less than 7 days.
    retention_days: int = 7

    @property
    def location(self) -> str:
        """Where tables live; the catalog only accepts locations under it."""
        return f"s3://{self.bucket}/warehouse"


@dataclass(frozen=True)
class Notebooks:
    """Jupyter Kernel Gateway that runs the Python cells of notebooks."""

    gateway_url: str
    gateway_token: str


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
    lakehouse: Lakehouse | None = None
    notebooks: Notebooks | None = None
    google_sheets_enabled: bool = False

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
            lakehouse=_lakehouse(env),
            notebooks=_notebooks(env),
            google_sheets_enabled=env.get("RUNTIME_GOOGLE_SHEETS_ENABLED", "").lower() == "true",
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


def _lakehouse(env: dict[str, str]) -> Lakehouse | None:
    """Configured when RUNTIME_LAKEHOUSE_CATALOG_URL is set (deploy/compose.yaml sets it)."""
    catalog = env.get("RUNTIME_LAKEHOUSE_CATALOG_URL", "").rstrip("/")
    if not catalog:
        return None
    names = {k: _required(env, f"RUNTIME_LAKEHOUSE_{k}") for k in
             ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY", "TRINO_URL")}
    for key in ("RUNTIME_LAKEHOUSE_CATALOG_URL", "RUNTIME_LAKEHOUSE_S3_ENDPOINT",
                "RUNTIME_LAKEHOUSE_TRINO_URL"):
        if urlsplit(env[key]).scheme not in ("http", "https"):
            raise SettingsError(f"{key} must be an http(s) URL")
    bucket = env.get("RUNTIME_LAKEHOUSE_BUCKET", "lakehouse")
    warehouse = env.get("RUNTIME_LAKEHOUSE_WAREHOUSE", "lakehouse")
    for key, value in (("BUCKET", bucket), ("WAREHOUSE", warehouse)):
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", value):
            raise SettingsError(f"RUNTIME_LAKEHOUSE_{key} must be 3-63 characters: a-z, 0-9, -")
    return Lakehouse(catalog_url=catalog, warehouse=warehouse, bucket=bucket,
                     s3_endpoint=names["S3_ENDPOINT"].rstrip("/"),
                     s3_access_key=names["S3_ACCESS_KEY"], s3_secret_key=names["S3_SECRET_KEY"],
                     s3_region=env.get("RUNTIME_LAKEHOUSE_S3_REGION", "us-east-1"),
                     trino_url=names["TRINO_URL"].rstrip("/"),
                     retention_days=_int(env, "RUNTIME_LAKEHOUSE_RETENTION_DAYS", 7, 7, 365))


def _notebooks(env: dict[str, str]) -> Notebooks | None:
    """Configured when RUNTIME_NOTEBOOK_GATEWAY_URL is set (deploy/compose.yaml sets it)."""
    url = env.get("RUNTIME_NOTEBOOK_GATEWAY_URL", "").rstrip("/")
    if not url:
        return None
    if urlsplit(url).scheme not in ("http", "https"):
        raise SettingsError("RUNTIME_NOTEBOOK_GATEWAY_URL must be an http(s) URL")
    token = _required(env, "RUNTIME_NOTEBOOK_GATEWAY_TOKEN")
    if len(token) < MIN_SECRET_LENGTH:
        raise SettingsError(f"RUNTIME_NOTEBOOK_GATEWAY_TOKEN must be at least "
                            f"{MIN_SECRET_LENGTH} characters")
    return Notebooks(gateway_url=url, gateway_token=token)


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
