"""BigQuery loads into pre-created datasets using the customer's service account."""

from __future__ import annotations

from contextlib import closing

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pipecrate.connectors import Check, ConfigError, TestResult
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings
from pipecrate.sources import google

SCOPE = "https://www.googleapis.com/auth/bigquery"
TIMEOUT = 10
DATASET = r"^[a-zA-Z0-9_]+$"
HINTS = {
    "project": "Enter the Google Cloud project ID, for example my-analytics-project.",
    "schema": "Enter a dataset ID using only letters, digits and underscores.",
    "location": "Enter the dataset location, for example US, EU or asia-southeast1.",
    "stagingDataset": "Enter a dataset ID using only letters, digits and underscores.",
}


class BigQueryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: str = Field(pattern=r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
    dataset: str = Field(alias="schema", pattern=DATASET, max_length=1016)
    location: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9-]{0,62}$")
    staging_dataset: str | None = Field(default=None, alias="stagingDataset",
                                        pattern=DATASET, max_length=1024)

    @field_validator("location")
    @classmethod
    def _location(cls, value: str) -> str:
        normalized = value.lower()
        return normalized.upper() if normalized in ("us", "eu") else normalized


class BigQueryDestination:
    id = "bigquery"
    title = "Google BigQuery"
    description = "Load into your BigQuery project using a service account."
    fields = (
        FormField("project", "Project ID", required=True, placeholder="my-analytics-project"),
        FormField("schema", "Dataset ID", required=True, placeholder="raw",
                  help="Create this dataset in BigQuery before connecting."),
        FormField("location", "Dataset location", doc="bigquery-datasets",
                  required=True, placeholder="asia-southeast1",
                  help="Use the same location as both BigQuery datasets."),
        FormField("stagingDataset", "Staging dataset ID", placeholder="raw_staging",
                  help="Create a separate dataset for Replace and Upsert. "
                       "Defaults to the Dataset ID followed by _staging."),
        FormField("credentials", "Service account JSON", doc="google-key",
                  kind="file", required=True,
                  secret=True, accept=".json,application/json", max_bytes=google.KEY_LIMIT,
                  paste=True, help="Grant BigQuery Job User on the project and "
                                   "BigQuery Data Editor on both datasets."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict]:
        try:
            parsed = BigQueryConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError.from_pydantic(exc, HINTS) from exc
        staging = parsed.staging_dataset or f"{parsed.dataset}_staging"
        if staging.casefold() == parsed.dataset.casefold():
            raise ConfigError({"stagingDataset": "Choose a different dataset for staging."})
        data = parsed.model_dump(by_alias=True)
        data["stagingDataset"] = staging
        return data, google.key_from(secret, stored_secret, SCOPE)

    def target(self, config: dict) -> str:
        return f"{config['project']}.{config['schema']} · {config['location']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return google.masks(secret)

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        from google.api_core.exceptions import Forbidden, GoogleAPIError, NotFound
        from google.auth.exceptions import GoogleAuthError
        from google.cloud import bigquery
        from requests import RequestException

        project, location = config["project"], config["location"]
        checks: list[Check] = []
        try:
            client = bigquery.Client(project=project, location=location,
                                     credentials=google.credentials(secret or {}, SCOPE))
            with closing(client):
                for kind, label, dataset_id in (
                    ("dataset", "Destination dataset", config["schema"]),
                    ("staging", "Staging dataset", config["stagingDataset"]),
                ):
                    reference = f"{project}.{dataset_id}"
                    try:
                        dataset = client.get_dataset(reference, retry=None, timeout=TIMEOUT)
                    except (Forbidden, NotFound):
                        checks.append(Check(kind, label, False,
                                            f"Cannot read {reference}. Create the dataset and "
                                            "grant the service account BigQuery Data Editor."))
                        continue
                    actual = dataset.location or "unknown"
                    ok = actual.casefold() == location.casefold()
                    message = (f"{reference} is available in {location}." if ok else
                               f"{reference} is in {actual}. Use datasets in {location}.")
                    checks.append(Check(kind, label, ok, message))
                if not all(check.ok for check in checks):
                    return TestResult(False, checks)
                client.query("SELECT 1", retry=None, job_retry=None, timeout=TIMEOUT,
                             job_config=bigquery.QueryJobConfig(dry_run=True,
                                                               use_query_cache=False))
        except Forbidden:
            checks.append(Check("jobs", "Permission to run jobs", False,
                                "Enable the BigQuery API and grant BigQuery Job User "
                                f"on {project}."))
        except (GoogleAuthError, ValueError, KeyError):
            checks.append(Check("connect", "Sign in to Google", False,
                                "Google could not authenticate the service account. "
                                "Check that the JSON key is still active."))
        except (GoogleAPIError, RequestException):
            checks.append(Check("connect", "Connect to BigQuery", False,
                                "BigQuery could not complete the check. Verify the project, "
                                "API access and network, then retry."))
        else:
            checks.append(Check("jobs", "Permission to run jobs", True,
                                "BigQuery accepted a dry run."))
        return TestResult(all(check.ok for check in checks), checks)

    def dlt_target(self, config: dict, secret: dict | None, settings: Settings):
        from dlt.destinations import bigquery

        project = config["project"]
        destination = bigquery(
            credentials={**(secret or {}), "project_id": project},
            project_id=project,
            location=config["location"],
            staging_dataset_name_layout=config["stagingDataset"],
            enable_dataset_name_normalization=False,
            replace_strategy="insert-from-staging",
        )
        return destination, config["schema"]
