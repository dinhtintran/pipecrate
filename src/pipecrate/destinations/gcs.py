"""Write Parquet files to a Google Cloud Storage bucket with a service account (D-033).

Like Amazon S3: Replace and Append, files under gs://bucket/prefix/dataset/<table>/. The key
is the same kind as for Google Sheets, GA4 and BigQuery (sources/google.py).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipecrate.connectors import Check, ConfigError, TestResult
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings
from pipecrate.sources import SourceReadError, google

SCOPE = "https://www.googleapis.com/auth/devstorage.read_write"
API = "https://storage.googleapis.com/storage/v1/b"
PREFIX = r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$"
HINTS = {
    "bucket": "Enter a bucket name with lowercase letters, digits, dots, dashes or _.",
    "prefix": "Use letters, digits, dots, dashes or underscores in path segments.",
    "schema": "Use lowercase letters, digits and underscores, starting with a letter.",
}


class GcsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,61}[a-z0-9]$")
    prefix: str | None = Field(default=None, max_length=512, pattern=PREFIX)
    dataset: str = Field(alias="schema", default="raw", pattern=r"^[a-z][a-z0-9_]{0,62}$")


def object_prefix(config: dict) -> str:
    return "/".join(part for part in (config.get("prefix"), config["schema"]) if part)


class GcsDestination:
    id = "gcs"
    title = "Google Cloud Storage"
    description = "Write Parquet files to a Google Cloud Storage bucket."
    sync_modes = ("full", "append")
    loader_file_format = "parquet"
    fields = (
        FormField("bucket", "Bucket name", required=True, placeholder="my-data-bucket"),
        FormField("prefix", "Bucket prefix", placeholder="imports/team",
                  help="Optional path within the bucket."),
        FormField("schema", "Dataset folder", required=True, default="raw",
                  help="A dedicated folder for PipeCrate files and pipeline state."),
        FormField("credentials", "Service account key (JSON)", doc="google-key",
                  kind="file", required=True,
                  secret=True, accept=".json,application/json", max_bytes=google.KEY_LIMIT,
                  paste=True, help="Grant it Storage Object Admin on the bucket."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = GcsConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, HINTS) from exc
        key = google.key_from(secret, stored_secret, SCOPE)
        if not google.project_of(key["client_email"]):
            raise ConfigError({"credentials": "Use a service account key "
                                              "(…@project.iam.gserviceaccount.com)."})
        return {**parsed.model_dump(by_alias=True), "serviceAccount": key["client_email"]}, key

    def target(self, config: dict) -> str:
        return f"gs://{config['bucket']}/{object_prefix(config)}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return google.masks(secret)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        label = "List the bucket folder"
        try:
            google.call("GET", f"{API}/{config['bucket']}/o", secret or {}, SCOPE,
                        what="the bucket", params={"prefix": object_prefix(config) + "/",
                                                   "maxResults": 1, "fields": "items/name"},
                        denied=f"Grant {{email}} Storage Object Admin on bucket "
                               f"{config['bucket']}, and check the bucket name.")
        except SourceReadError as exc:
            return TestResult(False, [Check("bucket", label, False, str(exc))])
        return TestResult(True, [Check("bucket", label, True, f"Can list {self.target(config)}.")])

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import filesystem

        key = secret or {}
        url = f"gs://{config['bucket']}"
        if config.get("prefix"):
            url += "/" + config["prefix"]
        credentials = {"project_id": google.project_of(key.get("client_email", "")),
                       "client_email": key.get("client_email"),
                       "private_key": key.get("private_key")}
        return filesystem(bucket_url=url, credentials=credentials), config["schema"]
