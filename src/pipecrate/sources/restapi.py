"""Any JSON API, described in a form: base URL, authentication and endpoints (D-029).

Built on dlt's REST API source, which detects the records in a response and the paging
style (next links, cursors, offsets, page numbers). Each endpoint becomes a table.
- Authentication: none, bearer token, API key (header or query parameter) or basic. The
  secret is kept encrypted and masked in logs.
- Every run reads all pages. Append and Upsert filter by a cursor field on the PipeCrate
  side (no query parameter is assumed), and Upsert needs an `id` field.
- Nested objects and arrays stay in one JSON column each, so an endpoint is one table.
This is also the base for API sources with a fixed setup (Shopify, HubSpot, KiotViet...).
"""

# No `from __future__ import annotations`: the rest of PipeCrate's sources do not need it
# and dlt inspects resource annotations at runtime.
import re
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError
from pipecrate.sources.sql import suggest_cursor

AUTH = ("None", "Bearer token", "API key in a header", "API key in the query", "Basic")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
PATH_RE = re.compile(r"^/?[A-Za-z0-9._~!$&'()*+,;=:@%/?-]{0,500}$")
SELECTOR_RE = re.compile(r"^[A-Za-z0-9_.\[\]*$-]{0,200}$")
KEY_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_ENDPOINTS = 50
SAMPLE = 100
TIMEOUT = 30
SCHEMA = "api"
TIME_HINT = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?")


def endpoints(text: str) -> list[tuple[str, str]]:
    """Lines of `name: /path` (or just `/path`) as (table name, path)."""
    found: list[tuple[str, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, path = line.partition(":")
        if not sep or name.strip().startswith("/"):
            name, path = "", line
        path = path.strip()
        if not name.strip():  # name it after the last part of the path
            segments = [part for part in path.split("?")[0].split("/") if part]
            name = segments[-1] if segments else "data"
        name = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
        if not NAME_RE.match(name):
            raise ConfigError({"endpoints": f"Line {number}: start the table name with a "
                                            "letter."})
        if not path or not PATH_RE.match(path) or "://" in path:
            raise ConfigError({"endpoints": f"Line {number}: enter a path such as /v1/orders."})
        if name in {n for n, _ in found}:
            raise ConfigError({"endpoints": f"Line {number}: the table name {name!r} is used "
                                            "twice."})
        found.append((name, path))
    if not found:
        raise ConfigError({"endpoints": "List at least one endpoint, such as orders: /orders."})
    if len(found) > MAX_ENDPOINTS:
        raise ConfigError({"endpoints": f"List at most {MAX_ENDPOINTS} endpoints."})
    return found


def _type(value: Any) -> str:
    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, int):
        return "BIGINT"
    if isinstance(value, float):
        return "DOUBLE"
    if isinstance(value, dict | list):
        return "JSON"
    if isinstance(value, str) and TIME_HINT.match(value):
        return "TIMESTAMP"
    return "VARCHAR"


class RestApiSource:
    id = "rest-api"
    title = "REST API"
    description = "Read JSON from any HTTP API. Each endpoint becomes a table."
    name_placeholder = "Orders API"
    sync_modes = ("full", "append", "merge")
    fields = (
        FormField("baseUrl", "Base URL", required=True, placeholder="https://api.example.com"),
        FormField("auth", "Authentication", kind="select", default="None", options=AUTH),
        FormField("keyName", "Header or parameter name", required=True, placeholder="X-API-Key",
                  help="The header or query parameter that carries the key.",
                  depends="auth", when=AUTH[2:4]),
        FormField("username", "Username", required=True, depends="auth", when=("Basic",)),
        FormField("token", "Token, key or password", kind="password", required=True,
                  secret=True, depends="auth", when=AUTH[1:]),
        FormField("endpoints", "Endpoints", doc="rest-endpoints", kind="textarea", required=True,
                  placeholder="orders: /v1/orders\ncustomers: /v1/customers",
                  help="One per line: a table name, a colon, and the path after the base URL."),
        FormField("dataPath", "Records at", placeholder="data",
                  help="Where the list of records is in each response, such as data or "
                       "results.items. Leave empty to detect it."),
    )

    # -- settings ---------------------------------------------------------------------

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        base = str(config.get("baseUrl") or "").strip().rstrip("/")
        parts = urlsplit(base)
        if parts.scheme not in ("http", "https") or not parts.hostname or len(base) > 500 \
                or parts.username or parts.password:
            raise ConfigError({"baseUrl": "Enter an http:// or https:// address without a "
                                          "user name or password in it."})
        auth = config.get("auth") or "None"
        if auth not in AUTH:
            raise ConfigError({"auth": "Choose one of the listed methods."})
        key_name = str(config.get("keyName") or "").strip()
        if auth.startswith("API key") and not KEY_NAME_RE.match(key_name):
            raise ConfigError({"keyName": "Enter the header or parameter name, such as "
                                          "X-API-Key."})
        username = str(config.get("username") or "").strip()
        if auth == "Basic" and not 0 < len(username) <= 200:
            raise ConfigError({"username": "Enter the user name."})
        data_path = str(config.get("dataPath") or "").strip()
        if not SELECTOR_RE.match(data_path):
            raise ConfigError({"dataPath": "Use a path such as data or results.items."})
        text = str(config.get("endpoints") or "")
        endpoints(text)  # validates
        given = (secret or {}).get("token") or (stored_secret or {}).get("token") or ""
        if auth != "None" and not given:
            raise ConfigError({"token": "Required for this authentication method."})
        if len(given) > 8192:
            raise ConfigError({"token": "Use at most 8,192 characters."})
        parsed = {"baseUrl": base, "auth": auth, "keyName": key_name, "username": username,
                  "endpoints": text.strip(), "dataPath": data_path}
        return parsed, ({"token": given} if given else None)

    def target(self, config: dict) -> str:
        count = len(endpoints(config["endpoints"]))
        host = urlsplit(config["baseUrl"]).hostname
        return f"{host} · {count} endpoint{'' if count == 1 else 's'}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("token", "")]

    # -- reading ----------------------------------------------------------------------

    def _config(self, config: dict, secret: dict | None, chosen: list[tuple[str, str]],
                merge: set[str] = frozenset(), single_page: bool = False) -> dict:
        token = (secret or {}).get("token", "")
        auth = {
            "Bearer token": {"type": "bearer", "token": token},
            "API key in a header": {"type": "api_key", "name": config["keyName"],
                                    "api_key": token, "location": "header"},
            "API key in the query": {"type": "api_key", "name": config["keyName"],
                                     "api_key": token, "location": "query"},
            "Basic": {"type": "http_basic", "username": config["username"], "password": token},
        }.get(config["auth"])
        client: dict[str, Any] = {"base_url": config["baseUrl"] + "/",
                                  "headers": {"User-Agent": "PipeCrate",
                                              "Accept": "application/json"}}
        if auth:
            client["auth"] = auth
        if single_page:
            client["paginator"] = "single_page"
        resources = []
        for name, path in chosen:
            endpoint: dict[str, Any] = {"path": path.lstrip("/")}
            if config.get("dataPath"):
                endpoint["data_selector"] = config["dataPath"]
            resource: dict[str, Any] = {"name": name, "endpoint": endpoint}
            if name in merge:
                resource["primary_key"] = "id"
            resources.append(resource)
        return {"client": client, "resources": resources}

    def _sample(self, config: dict, secret: dict | None, name: str, path: str) -> list[dict]:
        from dlt.sources.rest_api import rest_api_source

        source = rest_api_source(self._config(config, secret, [(name, path)], single_page=True),
                                 name="rest_api_sample", max_table_nesting=0)
        rows: list[dict] = []
        for item in source.resources[name].add_limit(1):
            rows.extend(item if isinstance(item, list) else [item])
            if len(rows) >= SAMPLE:
                break
        return [r for r in rows if isinstance(r, dict)][:SAMPLE]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        name, path = endpoints(config["endpoints"])[0]
        masks = self.secrets(config, secret, settings)
        try:
            rows = self._sample(config, secret, name, path)
        except Exception as exc:  # noqa: BLE001 - HTTP, auth and parsing errors alike
            return TestResult(False, [Check("read", f"Read {path}", False,
                                            clean(_message(exc), masks))])
        detail = (f"Read {len(rows)} record{'' if len(rows) == 1 else 's'} from the first page."
                  if rows else "The first page has no records. Check the path and "
                               "\"Records at\".")
        return TestResult(bool(rows), [Check("read", f"Read {path}", bool(rows), detail)])

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict[str, Any]:
        tables = []
        for name, path in endpoints(config["endpoints"]):
            try:
                rows = self._sample(config, secret, name, path)
            except Exception as exc:  # noqa: BLE001 - HTTP, auth and parsing errors alike
                masks = [(secret or {}).get("token", "")]
                raise SourceReadError(f"{path}: {clean(_message(exc), masks)}") from None
            types: dict[str, str] = {}
            for row in rows:
                for key, value in row.items():
                    if value is not None and key not in types:
                        types[key] = _type(value)
                    types.setdefault(key, "VARCHAR")
            columns = [{"name": k, "type": t, "nullable": True} for k, t in types.items()]
            key = ["id"] if "id" in types else []
            cursor = suggest_cursor(columns)
            tables.append({"name": name, "columns": columns, "primaryKey": key,
                           "suggestedCursor": cursor,
                           "suggestedMode": "merge" if key and cursor else "full",
                           "supportedModes": list(self.sync_modes)})
        return {"schemas": [SCHEMA], "schema": SCHEMA, "tables": tables}

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        import dlt
        from dlt.sources.rest_api import rest_api_source

        known = dict(endpoints(config["endpoints"]))
        if schema != SCHEMA or any(t["name"] not in known for t in tables):
            raise SourceReadError("Choose endpoints listed in this source.")
        chosen = [(t["name"], known[t["name"]]) for t in tables]
        merge = {t["name"] for t in tables if t["mode"] == "merge"}
        rest = rest_api_source(self._config(config, secret, chosen, merge), name="rest_api")

        def wrapped(name: str):
            inner = rest.resources[name]

            # A plain resource around dlt's REST resource: the worker's cursor (Append,
            # Upsert) then filters records here, instead of dlt expecting a query parameter
            # the API may not have. Nesting is set per resource because the worker runs
            # with its own schema, which would drop a source-level setting.
            @dlt.resource(name=name, primary_key="id" if name in merge else None,
                          max_table_nesting=0)
            def records():
                yield from inner

            return records()

        @dlt.source(name="rest_api")
        def source():
            return [wrapped(name) for name, _ in chosen]

        yield source()


def _message(exc: Exception) -> str:
    """dlt wraps HTTP errors in pipeline errors; the innermost message says what happened."""
    seen: BaseException = exc
    while seen.__cause__ is not None or seen.__context__ is not None:
        seen = seen.__cause__ or seen.__context__
    text = str(seen) or type(seen).__name__
    response = getattr(seen, "response", None)
    if response is not None and getattr(response, "status_code", None):
        status = response.status_code
        hint = {401: "The API refused the credentials.", 403: "The API refused access.",
                404: "The path was not found."}.get(status, "")
        return f"HTTP {status}. {hint}".strip()
    return text
