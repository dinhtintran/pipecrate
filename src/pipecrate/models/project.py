"""Project specification contract (`pipecrate.yaml`): the declared intent of a project."""

from __future__ import annotations

import ipaddress
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pipecrate import API_VERSION
from pipecrate.models.module import ID_PATTERN, is_valid_id


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ProjectMetadata(_Strict):
    name: str = Field(pattern=ID_PATTERN, description="Project ID; kebab-case")
    description: str = ""
    industry: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{0,40}$",
        description="Optional business domain (e.g. ecommerce); used to suggest starters",
    )


class Deployment(_Strict):
    target: Literal["compose"] = "compose"
    environment: Literal["dev", "staging", "prod"] = "dev"
    projectName: str | None = Field(default=None, pattern=ID_PATTERN)
    bindAddress: str = Field(
        default="127.0.0.1",
        description="Host address published ports bind to. Loopback by default.",
    )

    @field_validator("bindAddress")
    @classmethod
    def _valid_ip(cls, value: str) -> str:
        ipaddress.ip_address(value)
        return value


class ModuleSelection(_Strict):
    enabled: bool = True
    mode: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class DataConventions(_Strict):
    zones: list[str] = Field(default_factory=lambda: ["bronze", "silver", "gold"])
    servingSchema: str = "gold"


class Data(_Strict):
    conventions: DataConventions = Field(default_factory=DataConventions)


class Features(_Strict):
    demoPipeline: bool = False
    biServing: bool = True


class Secrets(_Strict):
    provider: Literal["envFile"] = "envFile"


class ProjectSpecBody(_Strict):
    deployment: Deployment = Field(default_factory=Deployment)
    modules: dict[str, ModuleSelection] = Field(default_factory=dict)
    data: Data = Field(default_factory=Data)
    features: Features = Field(default_factory=Features)
    secrets: Secrets = Field(default_factory=Secrets)

    @field_validator("modules")
    @classmethod
    def _module_keys(cls, value: dict[str, ModuleSelection]) -> dict[str, ModuleSelection]:
        bad = [key for key in value if not is_valid_id(key)]
        if bad:
            raise ValueError(f"module keys must be module IDs (kebab-case): {', '.join(bad)}")
        return value


class ProjectSpec(_Strict):
    apiVersion: Literal["pipecrate.io/v1alpha1"] = API_VERSION
    kind: Literal["DataPlatformProject"] = "DataPlatformProject"
    metadata: ProjectMetadata
    spec: ProjectSpecBody = Field(default_factory=ProjectSpecBody)

    @property
    def name(self) -> str:
        return self.metadata.name

    @property
    def compose_project_name(self) -> str:
        return self.spec.deployment.projectName or self.metadata.name

    def enabled_modules(self) -> dict[str, ModuleSelection]:
        return {k: v for k, v in sorted(self.spec.modules.items()) if v.enabled}
