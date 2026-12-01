"""Azure Data Lake Storage Gen2 and Microsoft Fabric Lakehouse destinations (D-033).

- ADLS Gen2 (or any Azure Blob container): Parquet files, Replace and Append, like S3.
  Signs in with the storage account key or an Entra ID service principal.
- Fabric Lakehouse: Delta tables written straight into OneLake under
  `<lakehouse>/Tables/<schema>/`, so Fabric lists them as Lakehouse tables (SQL analytics
  endpoint, notebooks, Power BI Direct Lake). Replace, Append and Upsert (Delta merge).
  Signs in with a service principal that is a Contributor of the workspace.

All open source on our side: adlfs for files, delta-rs for Delta tables, azure-identity for
Entra ID. No Microsoft ODBC driver; the Fabric Warehouse is not a target (it needs one).
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

TIMEOUT = 10
PREFIX = r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$"
GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
ONELAKE_BLOB = "onelake.blob.fabric.microsoft.com"
ONELAKE_DFS = "onelake.dfs.fabric.microsoft.com"
AUTH = ("Account key", "Service principal")
SECRET_FIELDS = ("accountKey", "clientSecret")


class ServicePrincipal(BaseModel):
    tenantId: str | None = Field(default=None, pattern=rf"^({GUID}|[A-Za-z0-9.-]{{1,253}})$")
    clientId: str | None = Field(default=None, pattern=rf"^{GUID}$")


class AdlsConfig(ServicePrincipal):
    model_config = ConfigDict(extra="forbid")

    account: str = Field(pattern=r"^[a-z0-9]{3,24}$")
    container: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
    prefix: str | None = Field(default=None, max_length=512, pattern=PREFIX)
    dataset: str = Field(alias="schema", default="raw", pattern=r"^[a-z][a-z0-9_]{0,62}$")
    auth: Literal["Account key", "Service principal"] = "Account key"

    @field_validator("container")
    @classmethod
    def _container(cls, value: str) -> str:
        if "--" in value:
            raise ValueError("Container names cannot contain consecutive dashes.")
        return value

    @model_validator(mode="after")
    def _principal(self) -> AdlsConfig:
        if self.auth == "Service principal" and not (self.tenantId and self.clientId):
            raise ValueError("tenantId is required")
        if self.auth == "Account key":
            self.tenantId = self.clientId = None
        return self


class FabricConfig(ServicePrincipal):
    model_config = ConfigDict(extra="forbid")

    workspace: str = Field(pattern=rf"^({GUID}|[A-Za-z0-9][A-Za-z0-9_.-]{{0,255}})$")
    lakehouse: str = Field(pattern=rf"^({GUID}|[A-Za-z][A-Za-z0-9_]{{0,255}})$")
    # Lowercase: dlt writes the folder with its normalized (snake_case) name.
    dataset: str = Field(alias="schema", default="dbo", pattern=r"^[a-z][a-z0-9_]{0,62}$")

    @model_validator(mode="after")
    def _principal(self) -> FabricConfig:
        if not (self.tenantId and self.clientId):
            raise ValueError("tenantId is required")
        return self


def _secret(fields: tuple[str, ...], secret: dict | None, stored: dict | None,
            required: tuple[str, ...]) -> dict:
    given = {k: v for k, v in (secret or {}).items() if k in fields and v not in (None, "")}
    merged = {**(stored or {}), **given}
    merged = {k: v for k, v in merged.items() if k in required}
    missing = [k for k in required if not isinstance(merged.get(k), str) or not merged[k]
               or len(merged[k]) > 1024]
    if missing:
        raise ConfigError(dict.fromkeys(missing, "Required."))
    return merged


def _fields_error(exc: ValidationError, hints: dict) -> ConfigError:
    errors = ConfigError.from_pydantic(exc, hints)
    if "_" in errors.fields and errors.fields["_"].endswith(" is required"):
        errors.fields.pop("_")
        errors.fields.update({"tenantId": "Required.", "clientId": "Required."})
    return errors


def _quiet() -> None:
    """The Azure SDK logs every failed sign-in at WARNING; PipeCrate reports it once."""
    for name in ("azure.identity", "azure.core.pipeline.policies.http_logging_policy"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _container_client(account_url: str, container: str, credential):
    from azure.storage.blob import ContainerClient

    _quiet()
    return ContainerClient(account_url=account_url, container_name=container,
                           credential=credential, connection_timeout=TIMEOUT,
                           read_timeout=TIMEOUT, retry_total=0)


def _principal_credential(config: dict, secret: dict):
    from azure.identity import ClientSecretCredential

    return ClientSecretCredential(config["tenantId"], config["clientId"],
                                  secret["clientSecret"], connection_timeout=TIMEOUT)


def _list(client, prefix: str, label: str, target: str, secrets: list[str]) -> TestResult:
    """List one blob under the folder: proves sign-in, the container and read access."""
    from azure.core.exceptions import (
        ClientAuthenticationError,
        HttpResponseError,
        ResourceNotFoundError,
        ServiceRequestError,
    )

    try:
        with client:
            next(iter(client.list_blobs(name_starts_with=prefix, results_per_page=1)), None)
    except ClientAuthenticationError as exc:
        detail = _auth_hint(str(exc), secrets)
    except ResourceNotFoundError:
        detail = "The container (or Fabric workspace) was not found. Check its name."
    except HttpResponseError as exc:
        if exc.error_code in ("AuthenticationFailed", "InvalidAuthenticationInfo"):
            detail = "Azure did not accept the credentials. Check the account key or the " \
                     "service principal."
        else:
            detail = ("Access denied. Give the identity a data role on the container "
                      "(Storage Blob Data Contributor), or make the service principal a "
                      "Contributor of the Fabric workspace." if exc.status_code == 403 else
                      f"Azure rejected the request ({exc.status_code}). Check the settings.")
    except (ServiceRequestError, OSError, ValueError):
        detail = "Could not reach Azure. Check the account name and the network."
    else:
        return TestResult(True, [Check("storage", label, True, f"Can list {target}.")])
    return TestResult(False, [Check("storage", label, False, detail)])


def _auth_hint(message: str, secrets: list[str]) -> str:
    text = clean(message, secrets)
    if re.search(r"AADSTS7000215|invalid client secret", text, re.I):
        return "The client secret is wrong or expired."
    if re.search(r"AADSTS700016|AADSTS90002|authority configuration|tenant.*not found", text,
                 re.I):
        return "The tenant or client (application) ID is wrong."
    return "Azure did not accept the credentials. Check the key or the service principal."


class AdlsDestination:
    id = "adls"
    title = "Azure Data Lake Storage"
    description = "Write Parquet files to Azure Data Lake Storage Gen2 or Blob Storage."
    sync_modes = ("full", "append")
    loader_file_format = "parquet"
    fields = (
        FormField("account", "Storage account", required=True, placeholder="mydatalake"),
        FormField("container", "Container", required=True, placeholder="raw-data",
                  help="The file system (container) to write into. Create it first."),
        FormField("prefix", "Folder prefix", placeholder="imports/team",
                  help="Optional path within the container."),
        FormField("schema", "Dataset folder", required=True, default="raw",
                  help="A dedicated folder for PipeCrate files and pipeline state."),
        FormField("auth", "Sign in with", kind="select", default=AUTH[0], options=AUTH),
        FormField("accountKey", "Account key", doc="adls-key",
                  kind="password", secret=True, required=True,
                  depends="auth", when=AUTH[:1],
                  help="Storage account, Security + networking, Access keys."),
        FormField("tenantId", "Tenant ID", doc="entra-app",
                  required=True, depends="auth", when=AUTH[1:],
                  placeholder="00000000-0000-0000-0000-000000000000"),
        FormField("clientId", "Client (application) ID", doc="entra-app",
                  required=True, depends="auth",
                  when=AUTH[1:]),
        FormField("clientSecret", "Client secret", doc="entra-app",
                  kind="password", secret=True, required=True,
                  depends="auth", when=AUTH[1:],
                  help="Give the app Storage Blob Data Contributor on the container."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = AdlsConfig.model_validate(config)
        except ValidationError as exc:
            raise _fields_error(exc, {
                "account": "Use 3 to 24 lowercase letters and digits.",
                "container": "Use 3 to 63 lowercase letters, digits and single dashes.",
                "prefix": "Use letters, digits, dots, dashes or underscores in path segments.",
                "schema": "Use lowercase letters, digits and _, starting with a letter.",
                "tenantId": "Enter the directory (tenant) ID.",
                "clientId": "Enter the application (client) ID.",
            }) from exc
        required = ("accountKey",) if parsed.auth == AUTH[0] else ("clientSecret",)
        stored = _secret(SECRET_FIELDS, secret, stored_secret, required)
        return parsed.model_dump(by_alias=True, exclude_none=True), stored

    def target(self, config: dict) -> str:
        path = "/".join(p for p in (config.get("prefix"), config["schema"]) if p)
        return f"az://{config['container']}/{path} · {config['account']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [v for v in (secret or {}).values() if v]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        secret = secret or {}
        try:
            credential = secret["accountKey"] if config["auth"] == AUTH[0] else \
                _principal_credential(config, secret)
            client = _container_client(f"https://{config['account']}.blob.core.windows.net",
                                       config["container"], credential)
        except (KeyError, ValueError):
            return TestResult(False, [Check("storage", "List the folder", False,
                                            "Save the credentials first.")])
        prefix = "/".join(p for p in (config.get("prefix"), config["schema"]) if p) + "/"
        return _list(client, prefix, "List the folder", self.target(config),
                     self.secrets(config, secret, settings))

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import filesystem

        secret = secret or {}
        if config["auth"] == AUTH[0]:
            credentials = {"azure_storage_account_name": config["account"],
                           "azure_storage_account_key": secret.get("accountKey")}
        else:
            credentials = {"azure_storage_account_name": config["account"],
                           "azure_tenant_id": config["tenantId"],
                           "azure_client_id": config["clientId"],
                           "azure_client_secret": secret.get("clientSecret")}
        url = f"az://{config['container']}"
        if config.get("prefix"):
            url += "/" + config["prefix"]
        return filesystem(bucket_url=url, credentials=credentials), config["schema"]


def lakehouse_path(config: dict) -> str:
    """The Lakehouse item in OneLake: its ID, or `<name>.Lakehouse`."""
    lakehouse = config["lakehouse"]
    return lakehouse if re.fullmatch(GUID, lakehouse) else f"{lakehouse}.Lakehouse"


class FabricDestination:
    id = "fabric"
    title = "Microsoft Fabric Lakehouse"
    description = "Write Delta tables to a Fabric Lakehouse in OneLake."
    table_format = "delta"
    fields = (
        FormField("workspace", "Workspace", required=True, placeholder="Sales_Analytics",
                  help="The workspace name without spaces, or its ID from the Fabric URL."),
        FormField("lakehouse", "Lakehouse", required=True, placeholder="raw_lakehouse",
                  help="The Lakehouse name or ID. Create it with Lakehouse schemas enabled."),
        FormField("schema", "Schema", required=True, default="dbo",
                  help="Tables land in Tables/<schema>/."),
        FormField("tenantId", "Tenant ID", doc="entra-app", required=True,
                  placeholder="00000000-0000-0000-0000-000000000000"),
        FormField("clientId", "Client (application) ID", doc="entra-app", required=True),
        FormField("clientSecret", "Client secret", doc="entra-app",
                  kind="password", secret=True, required=True,
                  help="Add the app to the workspace as a Contributor (Manage access)."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = FabricConfig.model_validate(config)
        except ValidationError as exc:
            raise _fields_error(exc, {
                "workspace": "Enter the workspace name without spaces, or its ID.",
                "lakehouse": "Enter the Lakehouse name (letters, digits, _) or its ID.",
                "schema": "Use lowercase letters, digits and _, starting with a letter.",
                "tenantId": "Enter the directory (tenant) ID.",
                "clientId": "Enter the application (client) ID.",
            }) from exc
        stored = _secret(SECRET_FIELDS, secret, stored_secret, ("clientSecret",))
        return parsed.model_dump(by_alias=True), stored

    def target(self, config: dict) -> str:
        return f"{config['workspace']} / {lakehouse_path(config)} / Tables/{config['schema']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [v for v in (secret or {}).values() if v]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        try:
            client = _container_client(f"https://{ONELAKE_BLOB}", config["workspace"],
                                       _principal_credential(config, secret or {}))
        except (KeyError, ValueError):
            return TestResult(False, [Check("storage", "List the Lakehouse tables", False,
                                            "Save the client secret first.")])
        return _list(client, f"{lakehouse_path(config)}/Tables/", "List the Lakehouse tables",
                     self.target(config), self.secrets(config, secret, settings))

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import filesystem

        _quiet()
        url = f"abfss://{config['workspace']}@{ONELAKE_DFS}/{lakehouse_path(config)}/Tables"
        credentials = {"azure_storage_account_name": "onelake",
                       "azure_account_host": ONELAKE_BLOB,
                       "azure_tenant_id": config["tenantId"],
                       "azure_client_id": config["clientId"],
                       "azure_client_secret": (secret or {}).get("clientSecret")}
        return filesystem(bucket_url=url, credentials=credentials), config["schema"]
