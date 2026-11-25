"""Module manifest contract (`modules/<id>/module.yaml`)."""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from pipecrate import API_VERSION
from pipecrate.models.conditions import Condition

ID_PATTERN = r"^[a-z][a-z0-9-]{0,62}$"
CAPABILITY_PATTERN = r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*$"
ENV_NAME_PATTERN = r"^[A-Z][A-Z0-9_]*$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RuntimeKind(StrEnum):
    SERVICE = "service"  # long-running container(s)
    JOB = "job"  # on-demand / one-shot container(s)
    LOGICAL = "logical"  # library or table format; never a container
    EXTERNAL = "external"  # managed elsewhere; PipeCrate only generates client config


class Maturity(StrEnum):
    STABLE = "stable"  # runtime-verified for the listed targets
    EXPERIMENTAL = "experimental"  # renders, but not runtime-verified; warns
    UNSUPPORTED = "unsupported"  # visible in the catalog, blocked from generation


class Ownership(StrEnum):
    MANAGED = "managed"  # regenerated; user edits are detected and never silently lost
    SEED = "seed"  # written once if absent, then owned by the user


def safe_relative_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or value.strip() != value or not value:
        raise ValueError(f"path must be relative and stay inside the project: {value!r}")
    return str(path)


SafePath = Annotated[str, AfterValidator(safe_relative_path)]


class FileSpec(_Strict):
    template: SafePath
    dest: SafePath
    ownership: Ownership = Ownership.MANAGED
    executable: bool = False


class AssetSpec(_Strict):
    """A file or directory copied verbatim (no templating) into the generated project.

    Used for source trees that Compose builds into an image, so the generated project stays
    buildable without PipeCrate. Copied files are managed (edits are detected).
    """

    src: SafePath
    dest: SafePath
    exclude: list[str] = Field(default_factory=list,
                               description="Extra glob patterns (matched per path part)")


class Metadata(_Strict):
    id: str = Field(pattern=ID_PATTERN)
    displayName: str
    category: Literal[
        "ingestion", "storage", "processing", "orchestration", "serving", "observability",
        "infrastructure",
    ]
    description: str
    version: str = Field(description="Upstream component version this module is pinned to")


class Capability(_Strict):
    capability: str = Field(pattern=CAPABILITY_PATTERN)


class Dependency(_Strict):
    capability: str = Field(pattern=CAPABILITY_PATTERN)
    when: Condition | None = None
    reason: str = ""


class Secret(_Strict):
    name: str = Field(pattern=ENV_NAME_PATTERN)
    description: str
    generate: bool = Field(default=False, description="init-env.sh may generate a random value")


class Port(_Strict):
    name: str
    config: str = Field(pattern=r"^config(\.[A-Za-z_][A-Za-z0-9_]*)+$",
                        description="Dotted path (config.*) holding the host port")
    description: str = ""


class ComposeSpec(_Strict):
    template: SafePath
    services: list[str] = Field(min_length=1)
    primaryService: str | None = None

    @model_validator(mode="after")
    def _primary_in_services(self) -> ComposeSpec:
        if self.primaryService and self.primaryService not in self.services:
            raise ValueError("primaryService must be one of services")
        return self


class Configuration(_Strict):
    schema_: SafePath | None = Field(default=None, alias="schema")
    defaults: SafePath | None = None


class Resources(_Strict):
    memoryMb: int = Field(ge=0, description="Rough dev-mode memory estimate")


class ModuleSpec(_Strict):
    runtimeKind: RuntimeKind
    maturity: Maturity = Maturity.EXPERIMENTAL
    maturityNote: str = ""
    targets: list[Literal["compose"]] = Field(default_factory=list)
    modes: list[str] = Field(min_length=1, description="Supported modes; first is the default")
    implicitProvider: bool = Field(
        default=False,
        description="May be added automatically when a selected module needs its capability",
    )
    provides: list[Capability] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    compose: ComposeSpec | None = None
    files: list[FileSpec] = Field(default_factory=list)
    assets: list[AssetSpec] = Field(default_factory=list)
    configuration: Configuration = Field(default_factory=Configuration)
    secrets: list[Secret] = Field(default_factory=list)
    ports: list[Port] = Field(default_factory=list)
    resources: Resources | None = None
    docs: SafePath | None = None

    @model_validator(mode="after")
    def _runtime_consistency(self) -> ModuleSpec:
        has_containers = self.runtimeKind in (RuntimeKind.SERVICE, RuntimeKind.JOB)
        if has_containers and "compose" in self.targets and self.compose is None:
            raise ValueError("service/job modules targeting compose need a 'compose' section")
        if not has_containers and self.compose is not None:
            raise ValueError(f"{self.runtimeKind} modules must not define compose services")
        return self


class ModuleManifest(_Strict):
    apiVersion: Literal["pipecrate.io/v1alpha1"] = API_VERSION
    kind: Literal["Module"] = "Module"
    metadata: Metadata
    spec: ModuleSpec

    @property
    def id(self) -> str:
        return self.metadata.id

    @property
    def capabilities(self) -> set[str]:
        return {c.capability for c in self.spec.provides}

    @property
    def default_mode(self) -> str:
        return self.spec.modes[0]

    @property
    def services(self) -> list[str]:
        return list(self.spec.compose.services) if self.spec.compose else []


def is_valid_id(value: str) -> bool:
    return re.match(ID_PATTERN, value) is not None
