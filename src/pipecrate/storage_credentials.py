"""Credentials passed to dlt's fsspec-backed filesystem connectors."""

from __future__ import annotations


def s3_credentials(config: dict, secret: dict | None) -> dict:
    if not secret:
        raise ValueError("Save the S3 access keys before connecting.")
    return {
        "aws_access_key_id": secret["accessKeyId"],
        "aws_secret_access_key": secret["secretAccessKey"],
        "aws_session_token": secret.get("sessionToken"),
        "region_name": config["region"],
        "endpoint_url": config.get("endpoint"),
    }


def gcs_credentials(secret: dict | None) -> dict:
    from pipecrate.sources.google import project_of

    key = secret or {}
    return {"project_id": project_of(key.get("client_email", "")),
            "client_email": key.get("client_email"), "private_key": key.get("private_key")}


def adls_credentials(config: dict, secret: dict | None) -> dict:
    secret = secret or {}
    credentials = {"azure_storage_account_name": config["account"]}
    if config.get("auth") == "Service principal":
        credentials.update({"azure_tenant_id": config["tenantId"],
                            "azure_client_id": config["clientId"],
                            "azure_client_secret": secret.get("clientSecret")})
    else:
        credentials["azure_storage_account_key"] = secret.get("accountKey")
    return credentials
