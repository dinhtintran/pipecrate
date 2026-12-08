"""Read CSV, Parquet, JSONL and Excel files from S3, GCS and ADLS (D-035).

The provider-specific classes validate credentials and locations. dlt's filesystem source
lists and reads the objects, and its file-level incremental cursor tracks modification time.
One path/glob is one table; use another connection for another table.
"""

import csv
import datetime as dt
import io
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.destinations.azure import AUTH, AdlsConfig
from pipecrate.destinations.s3 import S3Secret
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError, google
from pipecrate.sources.snapshot import column_name
from pipecrate.storage_credentials import adls_credentials, gcs_credentials, s3_credentials

MAX_PATTERN = 128
MAX_DISCOVERY_FILES = 5
MAX_SAMPLE_ROWS = 100
READ_SCOPE = "https://www.googleapis.com/auth/devstorage.read_only"
FORMAT_BY_SUFFIX = {".csv": "csv", ".parquet": "parquet", ".jsonl": "jsonl",
                    ".xlsx": "xlsx"}
FORMAT_HELP = "Use a glob ending in .csv, .parquet, .jsonl or .xlsx."
PREFIX_RE = r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$"


class S3SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
    region: str = Field(default="us-east-1", pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    prefix: str | None = Field(default=None, max_length=512, pattern=PREFIX_RE)
    endpoint: str | None = Field(default=None, max_length=255)

    @field_validator("bucket")
    @classmethod
    def _bucket(cls, value: str) -> str:
        if ".." in value:
            raise ValueError("Bucket names cannot contain consecutive periods.")
        return value

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(char.isspace() for char in value) or "\\" in value:
            raise ValueError("Enter an HTTP or HTTPS origin such as https://s3.example.com.")
        url = urlsplit(value)
        port = url.port
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.password is not None or url.path not in ("", "/")
                or url.query or url.fragment or port == 0):
            raise ValueError("Enter an HTTP or HTTPS origin such as https://s3.example.com.")
        return value.rstrip("/")


class GcsSourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,61}[a-z0-9]$")
    prefix: str | None = Field(default=None, max_length=512, pattern=PREFIX_RE)


def _pattern(value: str | None) -> tuple[str, str]:
    pattern = (value or "").strip()
    if not pattern or len(pattern) > MAX_PATTERN or pattern.startswith("/") \
            or "\\" in pattern or "://" in pattern or "\x00" in pattern \
            or any(part == ".." for part in pattern.split("/")):
        raise SourceReadError("Enter a relative folder and file glob.")
    if any(ord(char) < 32 or ord(char) == 127 for char in pattern):
        raise SourceReadError("The file glob contains an invalid character.")
    suffix = PurePosixPath(pattern).suffix.lower()
    file_format = FORMAT_BY_SUFFIX.get(suffix)
    if file_format is None:
        raise SourceReadError(FORMAT_HELP)
    return pattern, file_format


def _table_name(pattern: str, file_format: str) -> str:
    suffix = next(suffix for suffix, fmt in FORMAT_BY_SUFFIX.items() if fmt == file_format)
    leaf = PurePosixPath(pattern).name
    stem = leaf[:-len(suffix)] if leaf.lower().endswith(suffix) else leaf
    base = re.sub(r"[*?\[\]{}]+", "", stem).strip("._- ")
    if not base:
        parent = PurePosixPath(pattern).parent.name
        base = re.sub(r"[*?\[\]{}]+", "", parent).strip("._- ") or "data"
    return column_name(base, 1)


def _normalise_keys(row: dict) -> dict:
    normalised: dict[str, Any] = {}
    for position, (key, value) in enumerate(row.items(), 1):
        name = column_name(str(key), position)
        if name in normalised:
            raise SourceReadError("Two file columns have the same SQL-safe name. Rename one.")
        normalised[name] = value
    return normalised


def _csv_value(value: str | None) -> Any:
    if value is None or value == "":
        return None
    text = value.strip()
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    if re.fullmatch(r"-?(0|[1-9][0-9]*)", text):
        try:
            return int(text)
        except ValueError:
            pass
    if re.fullmatch(r"-?(?:[0-9]+\.[0-9]+|[0-9]+[eE][+-]?[0-9]+)", text):
        try:
            return float(text)
        except ValueError:
            pass
    iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        if "T" in iso or " " in iso:
            return dt.datetime.fromisoformat(iso)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso):
            return dt.date.fromisoformat(iso)
    except ValueError:
        pass
    return value


def _headers(values: list[Any]) -> list[str]:
    headers: list[str] = []
    for position, value in enumerate(values, 1):
        if value is None or not str(value).strip():
            raise SourceReadError(f"Column {position} needs a name in the header row.")
        name = column_name(str(value), position)
        if name in headers:
            raise SourceReadError(f"Column {position} duplicates another SQL-safe name.")
        headers.append(name)
    if not headers:
        raise SourceReadError("The file has no header row.")
    return headers


def _records(item: dict, file_format: str) -> Iterator[dict]:
    """Yield one file's rows, opening the FileItem through dlt's fsspec adapter."""
    label = str(item.get("file_name") or item.get("file_url") or "file")
    try:
        if file_format == "csv":
            with item.open() as binary:
                text = io.TextIOWrapper(binary, encoding="utf-8-sig", newline="")
                reader = csv.DictReader(text, strict=True)
                headers = _headers(list(reader.fieldnames or []))
                original = list(reader.fieldnames or [])
                for row in reader:
                    if None in row and any(value not in (None, "") for value in row[None]):
                        raise SourceReadError(f"{label}: a row has more cells than its header.")
                    yield {headers[i]: _csv_value(row.get(original[i]))
                           for i in range(len(headers))}
            return

        if file_format == "jsonl":
            with item.open() as binary:
                for number, raw in enumerate(binary, 1):
                    line = raw.decode("utf-8-sig" if number == 1 else "utf-8") \
                        if isinstance(raw, bytes) else raw
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        raise SourceReadError(f"{label}: invalid JSON on line {number}.") \
                            from None
                    if not isinstance(row, dict):
                        raise SourceReadError(f"{label}: each JSONL line must be an object.")
                    yield _normalise_keys(row)
            return

        if file_format == "parquet":
            import pyarrow.parquet as pq

            with item.open() as binary:
                parquet = pq.ParquetFile(binary)
                for batch in parquet.iter_batches(batch_size=10_000):
                    for row in batch.to_pylist():
                        yield _normalise_keys(row)
            return

        if file_format == "xlsx":
            from openpyxl import load_workbook

            with item.open() as binary:
                workbook = load_workbook(binary, read_only=True, data_only=True)
                try:
                    rows = workbook.active.iter_rows(values_only=True)
                    headers = _headers(list(next(rows, ())))
                    for row in rows:
                        values = list(row[:len(headers)])
                        if not any(value is not None and str(value).strip() for value in values):
                            continue
                        values.extend([None] * (len(headers) - len(values)))
                        yield dict(zip(headers, values, strict=True))
                finally:
                    workbook.close()
            return
    except SourceReadError:
        raise
    except (UnicodeDecodeError, csv.Error):
        raise SourceReadError(f"{label}: invalid UTF-8 CSV or malformed quoting.") from None
    except Exception:
        hint = {"csv": "invalid CSV", "jsonl": "could not read JSONL",
                "parquet": "could not read Parquet", "xlsx": "could not read the Excel workbook"}
        raise SourceReadError(f"{label}: {hint[file_format]}.") from None


def _kind(value: Any) -> str:
    if value is None:
        return "VARCHAR"
    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, int):
        return "BIGINT"
    if isinstance(value, float):
        return "DOUBLE"
    if isinstance(value, (dt.datetime, dt.date)):
        return "TIMESTAMP" if isinstance(value, dt.datetime) else "DATE"
    if isinstance(value, (dict, list, tuple)):
        return "JSON"
    if isinstance(value, bytes):
        return "BINARY"
    return "VARCHAR"


def _message(exc: Exception) -> str:
    seen: BaseException = exc
    while seen.__cause__ is not None or seen.__context__ is not None:
        seen = seen.__cause__ or seen.__context__  # type: ignore[assignment]
    return str(seen) or type(seen).__name__


class CloudStorageSource:
    id = ""
    title = ""
    description = ""
    name_placeholder = "Cloud files"
    sync_modes = ("full", "append")
    incremental_files = True
    fields: tuple = ()

    def bucket_url(self, config: dict) -> str:
        raise NotImplementedError

    def credentials(self, config: dict, secret: dict | None) -> dict:
        raise NotImplementedError

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [value for value in (secret or {}).values() if value]

    def target(self, config: dict) -> str:
        return self.bucket_url(config)

    def _files(self, config: dict, secret: dict | None, pattern: str,
               *, incremental: bool = False):
        from dlt.sources.filesystem import filesystem

        options = {}
        if incremental:
            import dlt

            options["incremental"] = dlt.sources.incremental(
                "modification_date", row_order="asc")
        return filesystem(bucket_url=self.bucket_url(config), credentials=self.credentials(
            config, secret), file_glob=pattern, files_per_page=100, **options)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        label = "List and read files"
        try:
            item = next(iter(self._files(config, secret, "**/*").add_limit(1)), None)
            if item is None:
                detail = f"Can list {self.target(config)}; it has no files yet."
            else:
                with item.open() as stream:
                    stream.read(1)
                detail = f"Can list and read files under {self.target(config)}."
        except Exception as exc:  # noqa: BLE001 - storage SDKs wrap provider errors
            detail = clean(_message(exc), self.secrets(config, secret, settings))
            return TestResult(False, [Check("storage", label, False, detail)])
        return TestResult(True, [Check("storage", label, True, detail)])

    def _prompt(self, config: dict) -> dict:
        return {"label": "Folder and file glob", "placeholder": "orders/*.csv",
                "help": f"Enter a path relative to {self.target(config)}. One glob becomes one "
                        "table; matching files should have compatible columns. " + FORMAT_HELP,
                "action": "Find files"}

    def discover(self, config: dict, secret: dict | None, schema: str | None) -> dict:
        prompt = self._prompt(config)
        if not schema:
            return {"schemas": [], "schema": "", "tables": [], "schemaPrompt": prompt}
        try:
            pattern, file_format = _pattern(schema)
            items = []
            for item in self._files(config, secret, pattern).add_limit(1):
                items.append(item)
                if len(items) >= MAX_DISCOVERY_FILES:
                    break
            if not items:
                raise SourceReadError(f"No files matched {pattern!r}. Check the folder and glob.")
            sample: list[dict] = []
            for item in items:
                for row in _records(item, file_format):
                    sample.append(row)
                    if len(sample) >= MAX_SAMPLE_ROWS:
                        break
                if len(sample) >= MAX_SAMPLE_ROWS:
                    break
            if not sample:
                raise SourceReadError("The matching files contain no rows to discover.")
            types: dict[str, str | None] = {}
            for row in sample:
                for name, value in row.items():
                    types.setdefault(name, None)
                    if value is None:
                        continue
                    found = _kind(value)
                    previous = types.get(name)
                    if previous is None:
                        types[name] = found
                    elif previous == found:
                        continue
                    elif previous in ("BIGINT", "DOUBLE") and found in ("BIGINT", "DOUBLE"):
                        types[name] = "DOUBLE"
                    else:
                        types[name] = "VARCHAR"
            name = _table_name(pattern, file_format)
            table = {"name": name,
                     "columns": [{"name": key, "type": value or "VARCHAR", "nullable": True}
                                 for key, value in types.items()],
                     "primaryKey": [], "suggestedMode": "append", "suggestedCursor": None,
                     "supportedModes": list(self.sync_modes), "incrementalFiles": True}
            return {"schemas": [pattern], "schema": pattern, "tables": [table],
                    "schemaPrompt": prompt}
        except SourceReadError:
            raise
        except Exception as exc:  # noqa: BLE001 - storage SDKs wrap provider errors
            detail = clean(_message(exc), self.secrets(config, secret, None))
            raise SourceReadError(detail) from None

    def check_tables(self, config: dict, secret: dict | None, schema: str,
                     tables: list[dict]) -> None:
        pattern, file_format = _pattern(schema)
        expected = _table_name(pattern, file_format)
        if len(tables) != 1 or tables[0].get("name") != expected:
            raise SourceReadError("Choose the table discovered for this folder and glob.")
        if tables[0].get("mode") not in self.sync_modes:
            raise SourceReadError(f"{self.title} supports Replace and Append new files.")
        if tables[0].get("cursor"):
            raise SourceReadError("This source tracks file modification time automatically; "
                                  "remove the row cursor.")

    @contextmanager
    def extract(self, config: dict, secret: dict | None, schema: str,
                tables: list[dict]):
        import dlt

        if len(tables) != 1:
            raise SourceReadError("Choose one folder and glob per connection.")
        table = tables[0]
        pattern, file_format = _pattern(schema)
        name = _table_name(pattern, file_format)
        if table.get("name") != name or table.get("mode") not in self.sync_modes:
            raise SourceReadError("The saved table no longer matches this folder and glob.")
        full_reload = bool(table.get("_full_reload"))
        files = self._files(config, secret, pattern,
                            incremental=table["mode"] == "append" and not full_reload)
        if file_format == "csv":
            from dlt.sources.filesystem import read_csv

            records = (files | read_csv()).with_name(name)
        elif file_format == "jsonl":
            from dlt.sources.filesystem import read_jsonl

            records = (files | read_jsonl()).with_name(name)
        elif file_format == "parquet":
            from dlt.sources.filesystem import read_parquet

            records = (files | read_parquet()).with_name(name)
        else:
            @dlt.transformer(data_from=files, name=name, max_table_nesting=0)
            def read_workbooks(item):
                yield from _records(item, "xlsx")

            records = read_workbooks
        records.max_table_nesting = 0

        @dlt.source(name=self.id.replace("-", "_") + "_files")
        def source():
            return [records]

        yield source()


class S3FilesSource(CloudStorageSource):
    id = "s3"
    title = "Amazon S3 files"
    description = "Read CSV, Parquet, JSONL and Excel files from an S3 bucket."
    name_placeholder = "S3 orders files"
    fields = (
        FormField("bucket", "Bucket name", required=True, placeholder="my-data-bucket"),
        FormField("region", "Region", required=True, default="us-east-1"),
        FormField("prefix", "Folder prefix", placeholder="imports/team",
                  help="Optional base path within the bucket."),
        FormField("endpoint", "S3-compatible endpoint", placeholder="https://s3.example.com",
                  help="Leave blank for Amazon S3."),
        FormField("accessKeyId", "Access key ID", doc="source-s3-keys",
                  required=True, secret=True, kind="password"),
        FormField("secretAccessKey", "Secret access key", required=True,
                  secret=True, kind="password"),
        FormField("sessionToken", "Session token", secret=True, kind="password",
                  help="For temporary AWS credentials."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = S3SourceConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, {
                "bucket": "Enter a valid S3 bucket name.",
                "prefix": "Use letters, digits, dots, dashes or underscores in path segments.",
                "endpoint": "Enter an HTTP or HTTPS origin, such as https://s3.example.com.",
            }) from exc
        given = {key: value for key, value in (secret or {}).items() if value not in (None, "")}
        merged = {**(stored_secret or {}), **given}
        if ("accessKeyId" in given or "secretAccessKey" in given) and "sessionToken" not in given:
            merged.pop("sessionToken", None)
        try:
            keys = S3Secret.model_validate(merged).model_dump(exclude_none=True)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, {
                "accessKeyId": "Enter a valid access key ID.",
                "secretAccessKey": "Enter a valid secret access key.",
                "sessionToken": "Enter a valid session token.",
            }) from exc
        return parsed.model_dump(exclude_none=True), keys

    def bucket_url(self, config: dict) -> str:
        base = f"s3://{config['bucket']}"
        return base + ("/" + config["prefix"] if config.get("prefix") else "")

    def credentials(self, config: dict, secret: dict | None) -> dict:
        return s3_credentials(config, secret)


class GcsFilesSource(CloudStorageSource):
    id = "gcs"
    title = "Google Cloud Storage files"
    description = "Read CSV, Parquet, JSONL and Excel files from a Cloud Storage bucket."
    name_placeholder = "GCS orders files"
    fields = (
        FormField("bucket", "Bucket name", required=True, placeholder="my-data-bucket"),
        FormField("prefix", "Folder prefix", placeholder="imports/team",
                  help="Optional base path within the bucket."),
        FormField("credentials", "Service account key (JSON)", doc="google-key",
                  kind="file", required=True, secret=True, accept=".json,application/json",
                  max_bytes=google.KEY_LIMIT, paste=True,
                  help="Grant the service account Storage Object Viewer on the bucket."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = GcsSourceConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, {
                "bucket": "Enter a valid Cloud Storage bucket name.",
                "prefix": "Use letters, digits, dots, dashes or underscores in path segments.",
            }) from exc
        key = google.key_from(secret, stored_secret, READ_SCOPE)
        if not google.project_of(key["client_email"]):
            raise ConfigError({"credentials": "Use a service account key "
                                              "(name@project.iam.gserviceaccount.com)."})
        values = parsed.model_dump(exclude_none=True)
        values["serviceAccount"] = key["client_email"]
        return values, key

    def target(self, config: dict) -> str:
        return self.bucket_url(config)

    def bucket_url(self, config: dict) -> str:
        base = f"gs://{config['bucket']}"
        return base + ("/" + config["prefix"] if config.get("prefix") else "")

    def credentials(self, config: dict, secret: dict | None) -> dict:
        return gcs_credentials(secret)

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return google.masks(secret)


class AdlsFilesSource(CloudStorageSource):
    id = "adls"
    title = "Azure Data Lake Storage files"
    description = "Read CSV, Parquet, JSONL and Excel files from ADLS Gen2 or Blob Storage."
    name_placeholder = "ADLS orders files"
    fields = (
        FormField("account", "Storage account", required=True, placeholder="mydatalake"),
        FormField("container", "Container", required=True, placeholder="raw-data"),
        FormField("prefix", "Folder prefix", placeholder="imports/team",
                  help="Optional base path within the container."),
        FormField("auth", "Sign in with", kind="select", default=AUTH[0], options=AUTH),
        FormField("accountKey", "Account key", doc="source-adls-keys", kind="password",
                  secret=True, required=True, depends="auth", when=AUTH[:1]),
        FormField("tenantId", "Tenant ID", doc="entra-app", required=True,
                  depends="auth", when=AUTH[1:]),
        FormField("clientId", "Client (application) ID", doc="entra-app", required=True,
                  depends="auth", when=AUTH[1:]),
        FormField("clientSecret", "Client secret", doc="entra-app", kind="password",
                  secret=True, required=True, depends="auth", when=AUTH[1:]),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = AdlsConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, {
                "account": "Use 3 to 24 lowercase letters and digits.",
                "container": "Use 3 to 63 lowercase letters, digits and single dashes.",
                "prefix": "Use letters, digits, dots, dashes or underscores in path segments.",
                "tenantId": "Enter the directory (tenant) ID.",
                "clientId": "Enter the application (client) ID.",
            }) from exc
        required = ("accountKey",) if parsed.auth == AUTH[0] else ("clientSecret",)
        given = {key: value for key, value in (secret or {}).items()
                 if key in ("accountKey", "clientSecret") and value not in (None, "")}
        merged = {**(stored_secret or {}), **given}
        merged = {key: merged[key] for key in required if merged.get(key)}
        missing = [key for key in required if not isinstance(merged.get(key), str)
                   or not merged[key] or len(merged[key]) > 1024]
        if missing:
            raise ConfigError(dict.fromkeys(missing, "Required."))
        values = parsed.model_dump(by_alias=True, exclude_none=True)
        values.pop("schema", None)
        return values, merged

    def target(self, config: dict) -> str:
        path = "/".join(p for p in (config.get("prefix"),) if p)
        root = f"az://{config['container']}" + ("/" + path if path else "")
        return f"{root} · {config['account']}"

    def bucket_url(self, config: dict) -> str:
        base = f"az://{config['container']}"
        return base + ("/" + config["prefix"] if config.get("prefix") else "")

    def credentials(self, config: dict, secret: dict | None) -> dict:
        return adls_credentials(config, secret)


def registry() -> tuple[CloudStorageSource, ...]:
    return S3FilesSource(), GcsFilesSource(), AdlsFilesSource()
