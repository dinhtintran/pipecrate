"""MongoDB: each collection of one database becomes a table (D-029).

- Connection: a connection string (mongodb:// or mongodb+srv://, so MongoDB Atlas works),
  kept encrypted like a password, and the database name.
- Discovery samples documents for the top-level fields and their types. `_id` is the key;
  a time field such as `updated_at` is suggested as the cursor.
- Incremental runs push the cursor into the query (`{cursor: {$gte: last}}`), so a run reads
  only new and changed documents. Nested objects and arrays stay in one JSON column each,
  so a collection is one table.
"""

# No `from __future__ import annotations`: dlt reads the resource's `cursor` annotation at
# runtime to pass the incremental state in (string annotations would hide it).
import datetime as dt
import re
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError
from pipecrate.sources.sql import suggest_cursor

TIMEOUT_MS = 5000
SAMPLE = 200
MAX_COLLECTIONS = 1000
URI_RE = re.compile(r"^mongodb(\+srv)?://[^\s]{1,2040}$")
DATABASE_RE = re.compile(r"^[^/\\. \"$*<>:|?\x00]{1,63}$")


def _type(value: Any) -> str:
    from bson import ObjectId

    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, int):
        return "BIGINT"
    if isinstance(value, float):
        return "DOUBLE"
    if isinstance(value, dt.datetime):
        return "TIMESTAMP"
    if isinstance(value, dict | list):
        return "JSON"
    if isinstance(value, ObjectId | str):
        return "VARCHAR"
    return type(value).__name__.upper()


def plain(value: Any) -> Any:
    """BSON values as plain Python values that dlt and Iceberg can store."""
    from bson import Decimal128, ObjectId, Timestamp
    from bson.regex import Regex

    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, Decimal128):
        return Decimal(str(value.to_decimal()))
    if isinstance(value, Timestamp):
        return value.as_datetime()
    if isinstance(value, Regex):
        return value.pattern
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    if isinstance(value, bytes):
        return value.hex()
    return value


def _hosts(uri: str) -> str:
    """The host part of a connection string, without credentials (no DNS lookups)."""
    rest = uri.split("://", 1)[1]
    rest = rest.rsplit("@", 1)[-1]
    return re.split(r"[/?]", rest, maxsplit=1)[0]


def _password(uri: str) -> str:
    from urllib.parse import unquote

    credentials = uri.split("://", 1)[1].rsplit("@", 1)
    if len(credentials) < 2 or ":" not in credentials[0]:
        return ""
    return unquote(credentials[0].split(":", 1)[1])


class MongoSource:
    id = "mongodb"
    title = "MongoDB"
    description = "Copy collections from MongoDB 4.4+ or MongoDB Atlas."
    name_placeholder = "Shop MongoDB"
    sync_modes = ("full", "append", "merge")
    fields = (
        FormField("uri", "Connection string", doc="mongodb-uri",
                  kind="password", required=True, secret=True,
                  placeholder="mongodb+srv://reader:…@cluster0.example.mongodb.net",
                  help="A user with the read role on the database is enough."),
        FormField("database", "Database", required=True, placeholder="shop"),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        database = config.get("database")
        if not isinstance(database, str) or not DATABASE_RE.match(database.strip()):
            raise ConfigError({"database": "Enter the database name."})
        given = (secret or {}).get("uri") or (stored_secret or {}).get("uri")
        if not isinstance(given, str) or not URI_RE.match(given.strip()):
            raise ConfigError({"uri": "Enter a connection string starting with mongodb:// "
                                      "or mongodb+srv://."})
        return {"database": database.strip()}, {"uri": given.strip()}

    def target(self, config: dict) -> str:
        return config["database"]

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        uri = (secret or {}).get("uri", "")
        return [uri, _password(uri)]

    def client(self, secret: dict | None):
        from pymongo import MongoClient

        return MongoClient((secret or {}).get("uri", ""), appname="pipecrate",
                           serverSelectionTimeoutMS=TIMEOUT_MS, connectTimeoutMS=TIMEOUT_MS,
                           readPreference="secondaryPreferred", tz_aware=True)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        from pymongo.errors import PyMongoError

        masks = self.secrets(config, secret, settings)
        checks: list[Check] = []
        try:
            with self.client(secret) as client:
                version = client.server_info().get("version", "")
                checks.append(Check("connect", "Connect and sign in", True,
                                    f"Connected to MongoDB {version}."))
                names = self._collections(client[config["database"]])
                checks.append(Check("read", "Collections visible to this user", bool(names),
                                    f"Can see {len(names)} collection"
                                    f"{'' if len(names) == 1 else 's'} in {config['database']}."
                                    if names else f"No collections in {config['database']}. "
                                    "Check the database name and the user's roles."))
        except PyMongoError as exc:
            detail = clean(str(exc), masks)
            name, label = ("connect", "Connect and sign in") if not checks \
                else ("read", "Collections visible to this user")
            checks.append(Check(name, label, False, detail))
        return TestResult(all(c.ok for c in checks), checks)

    @staticmethod
    def _collections(db) -> list[str]:
        return sorted(n for n in db.list_collection_names(filter={"type": "collection"})
                      if not n.startswith("system."))[:MAX_COLLECTIONS]

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict[str, Any]:
        database = config["database"]
        with self.client(secret) as client:
            db = client[database]
            tables = [self._describe(db[name]) for name in self._collections(db)]
        return {"schemas": [database], "schema": database, "tables": tables}

    @staticmethod
    def _describe(collection) -> dict[str, Any]:
        types: dict[str, str] = {}
        for doc in collection.find({}, limit=SAMPLE):
            for key, value in doc.items():
                if value is not None and key not in types:
                    types[key] = _type(value)
                types.setdefault(key, "VARCHAR")
        columns = [{"name": k, "type": t, "nullable": k != "_id"} for k, t in types.items()]
        cursor = suggest_cursor(columns)
        return {"name": collection.name, "columns": columns, "primaryKey": ["_id"],
                "suggestedCursor": cursor, "suggestedMode": "merge" if cursor else "full",
                "supportedModes": list(MongoSource.sync_modes)}

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str, tables: list[dict]):
        import dlt

        if schema != config["database"]:
            raise SourceReadError("Choose collections from this source's database.")
        client = self.client(secret)
        db = client[config["database"]]

        def resource(name: str):
            # Nesting is set per resource: the worker runs with its own schema, which
            # would drop a source-level setting and split arrays into child tables.
            @dlt.resource(name=name, primary_key="_id", max_table_nesting=0)
            def documents(cursor: dlt.sources.incremental[Any] | None = None):
                query = {}
                if cursor is not None and cursor.last_value is not None:
                    # $gte: documents at the last value may have arrived after the last run;
                    # dlt drops the ones it already loaded.
                    query = {cursor.cursor_path: {"$gte": cursor.last_value}}
                batch: list[dict] = []
                for doc in db[name].find(query, batch_size=1000):
                    batch.append(plain(doc))
                    if len(batch) == 1000:
                        yield batch
                        batch = []
                if batch:
                    yield batch

            return documents()

        @dlt.source(name="mongodb", max_table_nesting=0)
        def source():
            return [resource(table["name"]) for table in tables]

        try:
            yield source()
        finally:
            client.close()
