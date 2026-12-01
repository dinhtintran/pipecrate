"""Write Parquet files to an existing Amazon S3 or compatible bucket."""

from __future__ import annotations

from contextlib import closing
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pipecrate.connectors import Check, ConfigError, TestResult
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings


class S3Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
    region: str = Field(default="us-east-1", pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    prefix: str | None = Field(
        default=None, max_length=512,
        pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$",
    )
    dataset: str = Field(alias="schema", default="raw", pattern=r"^[a-z][a-z0-9_]{0,62}$")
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
        port = url.port  # validate numeric ports
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.password is not None or url.path not in ("", "/")
                or url.query or url.fragment or port == 0):
            raise ValueError("Enter an HTTP or HTTPS origin such as https://s3.example.com.")
        return value.rstrip("/")


class S3Secret(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accessKeyId: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")
    secretAccessKey: str = Field(min_length=1, max_length=1024, pattern=r"^\S+$")
    sessionToken: str | None = Field(default=None, min_length=1, max_length=8192, pattern=r"^\S+$")


def _object_prefix(config: dict) -> str:
    return "/".join(part for part in (config.get("prefix"), config["schema"]) if part)


def _credentials(config: dict, secret: dict | None) -> dict:
    if not secret:
        raise ValueError("Save the S3 access keys before connecting.")
    return {
        "aws_access_key_id": secret["accessKeyId"],
        "aws_secret_access_key": secret["secretAccessKey"],
        "aws_session_token": secret.get("sessionToken"),
        "region_name": config["region"],
        "endpoint_url": config.get("endpoint"),
    }


class S3Destination:
    id = "s3"
    title = "Amazon S3"
    description = "Write Parquet files to an Amazon S3 or S3-compatible bucket."
    sync_modes = ("full", "append")
    loader_file_format = "parquet"
    fields = (
        FormField("bucket", "Bucket name", required=True, placeholder="my-data-bucket"),
        FormField("region", "Region", required=True, default="us-east-1"),
        FormField("prefix", "Bucket prefix", placeholder="imports/team",
                  help="Optional path within the bucket."),
        FormField("schema", "Dataset folder", required=True, default="raw",
                  help="A dedicated folder for PipeCrate files and pipeline state."),
        FormField("endpoint", "S3-compatible endpoint", placeholder="https://s3.example.com",
                  help="Leave blank for Amazon S3. Use HTTPS for endpoints over the internet."),
        FormField("accessKeyId", "Access key ID", doc="s3-keys",
                  required=True, secret=True, kind="password"),
        FormField("secretAccessKey", "Secret access key", required=True, secret=True,
                  kind="password"),
        FormField("sessionToken", "Session token", secret=True, kind="password",
                  help="For temporary AWS credentials. Enter all three values when rotating."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = S3Config.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, {
                "bucket": "Enter a bucket name with lowercase letters, digits, periods or dashes.",
                "prefix": "Use letters, digits, dots, dashes or underscores in path segments.",
                "schema": "Use lowercase letters, digits and underscores, starting with a letter.",
            }) from exc
        given = {k: v for k, v in (secret or {}).items() if v not in (None, "")}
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
        return parsed.model_dump(by_alias=True), keys

    def target(self, config: dict) -> str:
        return f"s3://{config['bucket']}/{_object_prefix(config)}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return list((secret or {}).values())

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError
        from botocore.session import get_session

        label = "List the bucket folder"
        addressing_style = "path" if config.get("endpoint") else "auto"
        client_config = Config(connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 1},
                               s3={"addressing_style": addressing_style})
        try:
            client = get_session().create_client("s3", **_credentials(config, secret),
                                                 config=client_config)
            with closing(client):
                client.list_objects_v2(Bucket=config["bucket"],
                                       Prefix=_object_prefix(config) + "/", MaxKeys=1)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            detail = {
                "AccessDenied": "Grant s3:ListBucket for the configured prefix.",
                "InvalidAccessKeyId": "Check the access key ID.",
                "SignatureDoesNotMatch": "Check the secret access key and region.",
                "ExpiredToken": "The session token expired. Enter fresh credentials.",
                "NoSuchBucket": "Create the bucket or check its name and region.",
                "PermanentRedirect": "Enter the bucket's AWS region.",
                "AuthorizationHeaderMalformed": "Check the bucket's region.",
            }.get(code, "S3 rejected the request. Check the credentials, bucket and region.")
        except (BotoCoreError, ValueError, OSError):
            detail = "Could not reach S3. Check the region, endpoint and network."
        else:
            return TestResult(True, [Check("bucket", label, True,
                                           f"Can list {self.target(config)}.")])
        return TestResult(False, [Check("bucket", label, False, detail)])

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import filesystem

        url = f"s3://{config['bucket']}"
        if config.get("prefix"):
            url += "/" + config["prefix"]
        destination = filesystem(bucket_url=url, credentials=_credentials(config, secret))
        return destination, config["schema"]
