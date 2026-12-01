"""Google APIs through a customer-owned service account (Sheets, Analytics, later Drive).

One key file, pasted or uploaded, signs in with a read-only scope chosen per API. Shared
safety for every Google source:
- the token endpoint is always Google's, never the one written in the key file;
- requests have timeouts, follow no redirects, and responses are capped;
- the private key is masked in logs, and errors say what to share or enable instead of
  echoing Google's response.
"""

from __future__ import annotations

import json
import re

from pipecrate.connectors import Check, ConfigError, TestResult
from pipecrate.sources import SourceReadError

KEY_LIMIT = 16 * 1024
RESPONSE_LIMIT = 5 * 1024 * 1024
ERROR_LIMIT = 64 * 1024
TOKEN_URL = "https://oauth2.googleapis.com/token"
SERVICE_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.googleapis\.com$")
API_TITLES = {
    "analyticsdata.googleapis.com": "Google Analytics Data API",
    "analyticsadmin.googleapis.com": "Google Analytics Admin API",
    "sheets.googleapis.com": "Google Sheets API",
    "storage.googleapis.com": "Cloud Storage API",
    "storage-api.googleapis.com": "Cloud Storage API",
    "bigquery.googleapis.com": "BigQuery API",
}


def credentials(key: dict, scope: str):
    from google.oauth2.service_account import Credentials

    return Credentials.from_service_account_info(key, scopes=[scope])


def parse_key(raw: str, scope: str, field: str = "credentials") -> dict:
    """The parts of a service account JSON key that PipeCrate keeps."""
    try:
        if len(raw.encode("utf-8")) > KEY_LIMIT:
            raise ValueError
        key = json.loads(raw)
        if not isinstance(key, dict) or key.get("type") != "service_account":
            raise ValueError
        values = {name: key[name] for name in ("client_email", "private_key")}
        if any(not isinstance(value, str) or not value for value in values.values()):
            raise ValueError
        key_id = key.get("private_key_id")
        if key_id and isinstance(key_id, str):
            values["private_key_id"] = key_id
        # Only accept the standard Google token endpoint. The key file cannot override it.
        values["token_uri"] = TOKEN_URL
        credentials(values, scope)
    except (ValueError, TypeError, KeyError):
        raise ConfigError({field: "Choose a valid Google service account JSON key."}) from None
    return values


def key_from(secret: dict | None, stored: dict | None, scope: str,
             field: str = "credentials") -> dict:
    """The key from a form (pasted or uploaded), or the saved one when none was given."""
    raw = (secret or {}).get(field)
    if raw is None and stored:
        return stored
    if isinstance(raw, str) and 0 < len(raw) <= KEY_LIMIT:
        return parse_key(raw, scope, field)
    raise ConfigError({field: "Choose a service account JSON key up to 16 KiB."})


def masks(secret: dict | None) -> list[str]:
    return list((secret or {}).get("private_key", "").splitlines())


def sign_in(secret: dict | None, scope: str, share: str) -> TestResult:
    """Get a token with the key. `share` says what to give the service account access to."""
    from google.auth import exceptions
    from google.auth.transport.requests import Request

    try:
        credentials(secret or {}, scope).refresh(Request())
    except (exceptions.RefreshError, exceptions.TransportError, ValueError, KeyError):
        return TestResult(False, [Check("signin", "Sign in to Google", False,
                                        "Google refused the key, or could not be reached. "
                                        "Check that the key is still active.")])
    email = (secret or {}).get("client_email", "")
    return TestResult(True, [Check("signin", "Sign in to Google", True,
                                   f"Signed in. {share.format(email=email)}")])


def call(method: str, url: str, key: dict, scope: str, *, what: str, denied: str,
         params: dict | None = None, body: dict | None = None) -> dict:
    """One JSON request. `denied` explains a 403/404 (what to share or enable), with
    {email} replaced by the service account's address."""
    from google.auth import exceptions
    from google.auth.transport.requests import AuthorizedSession
    from requests import RequestException

    try:
        with AuthorizedSession(credentials(key, scope), refresh_timeout=10) as session, \
                session.request(method, url, params=params, json=body, timeout=(5, 60),
                                max_allowed_time=90, stream=True,
                                allow_redirects=False) as response:
            if response.status_code == 400:
                raise SourceReadError(f"Google refused the request for {what}. Check the "
                                      "names and settings.")
            if response.status_code in (403, 404):
                email = key.get("client_email", "")
                off = disabled_api(response) if response.status_code == 403 else None
                raise SourceReadError(enable_message(off, email) if off
                                      else denied.format(email=email))
            if response.status_code == 429:
                raise SourceReadError("Google is rate limiting requests. Retry later.")
            if response.status_code != 200:
                raise SourceReadError(f"Google could not return {what}. Retry later.")
            content = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if len(content) + len(chunk) > RESPONSE_LIMIT:
                    raise SourceReadError(f"The response for {what} exceeds 5 MiB.")
                content.extend(chunk)
        data = json.loads(content)
        if not isinstance(data, dict):
            raise SourceReadError("Google returned an invalid response.")
        return data
    except exceptions.RefreshError:
        raise SourceReadError("Google could not authenticate the service account. "
                              "Check that the JSON key is still active.") from None
    except (exceptions.TransportError, RequestException):
        raise SourceReadError("Could not reach Google. Check the network and retry.") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise SourceReadError("Google returned an invalid response.") from None


def project_of(email: str) -> str:
    """name@my-project.iam.gserviceaccount.com -> my-project."""
    domain = email.partition("@")[2]
    suffix = ".iam.gserviceaccount.com"
    return domain.removesuffix(suffix) if domain.endswith(suffix) else ""


def disabled_api(response) -> str | None:
    """The API (such as analyticsdata.googleapis.com) when Google refused a request because
    it is turned off in the key's project. Only that name is taken from the response."""
    try:
        error = json.loads(response.raw.read(ERROR_LIMIT, decode_content=True)).get("error")
    except (ValueError, AttributeError, OSError):
        return None
    if not isinstance(error, dict):
        return None
    for detail in error.get("details") or []:
        if isinstance(detail, dict) and detail.get("reason") == "SERVICE_DISABLED":
            service = (detail.get("metadata") or {}).get("service", "")
            if isinstance(service, str) and SERVICE_RE.match(service):
                return service
    reasons = [e.get("reason") for e in error.get("errors") or [] if isinstance(e, dict)]
    return "the API" if "accessNotConfigured" in reasons else None


def enable_message(service: str, email: str) -> str:
    project = project_of(email)
    title = API_TITLES.get(service, service)
    if not (project and SERVICE_RE.match(service)):
        return (f"The {title} is turned off in the key's Google Cloud project. Enable it in "
                "APIs & Services, wait a minute, then retry.")
    return (f"The {title} is turned off in Google Cloud project {project}. Open "
            f"https://console.cloud.google.com/apis/library/{service}?project={project}, "
            "press Enable, wait a minute, then retry.")
