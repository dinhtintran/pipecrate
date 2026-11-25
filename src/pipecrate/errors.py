"""Shared issue model, exceptions and process exit codes.

Every layer (registry, resolver, validator, generator, adapters) reports problems as
`Issue` objects so the CLI and the future API can render them uniformly.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum

from pydantic import BaseModel


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1
    VALIDATION = 2
    UNSUPPORTED = 3
    MISSING_DEPENDENCY = 4
    RUNTIME = 5
    CANCELLED = 6


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class IssueCode(StrEnum):
    INVALID_SPEC = "invalid_spec"
    INVALID_MANIFEST = "invalid_manifest"
    INVALID_CONFIG = "invalid_config"
    PLAINTEXT_SECRET = "plaintext_secret"
    UNKNOWN_MODULE = "unknown_module"
    UNSUPPORTED_TARGET = "unsupported_target"
    UNSUPPORTED_MODE = "unsupported_mode"
    UNSUPPORTED_MODULE = "unsupported_module"
    MISSING_DEPENDENCY = "missing_dependency"
    NO_PROVIDER = "no_provider"
    AMBIGUOUS_PROVIDER = "ambiguous_provider"
    CONFLICT = "conflict"
    CYCLE = "cycle"
    PORT_CONFLICT = "port_conflict"
    EXPERIMENTAL = "experimental"
    FILE_CONFLICT = "file_conflict"


# Map the most severe issue code to a process exit code (first match wins).
_EXIT_PRIORITY: list[tuple[set[IssueCode], ExitCode]] = [
    (
        {IssueCode.UNKNOWN_MODULE, IssueCode.UNSUPPORTED_TARGET, IssueCode.UNSUPPORTED_MODE,
         IssueCode.UNSUPPORTED_MODULE},
        ExitCode.UNSUPPORTED,
    ),
    (
        {IssueCode.MISSING_DEPENDENCY, IssueCode.NO_PROVIDER, IssueCode.AMBIGUOUS_PROVIDER},
        ExitCode.MISSING_DEPENDENCY,
    ),
]


class Issue(BaseModel):
    severity: Severity
    code: IssueCode
    message: str
    module: str | None = None
    hint: str | None = None

    def __str__(self) -> str:
        where = f"[{self.module}] " if self.module else ""
        text = f"{self.severity.value}: {where}{self.message}"
        return f"{text}\n  hint: {self.hint}" if self.hint else text


def error(code: IssueCode, message: str, module: str | None = None,
          hint: str | None = None) -> Issue:
    return Issue(severity=Severity.ERROR, code=code, message=message, module=module, hint=hint)


def warning(code: IssueCode, message: str, module: str | None = None,
            hint: str | None = None) -> Issue:
    return Issue(severity=Severity.WARNING, code=code, message=message, module=module, hint=hint)


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity is Severity.ERROR for i in issues)


def exit_code_for(issues: list[Issue]) -> ExitCode:
    errors = {i.code for i in issues if i.severity is Severity.ERROR}
    if not errors:
        return ExitCode.OK
    for codes, exit_code in _EXIT_PRIORITY:
        if errors & codes:
            return exit_code
    return ExitCode.VALIDATION


class PipeCrateError(Exception):
    """Base error carrying an exit code and optional structured issues."""

    exit_code: ExitCode = ExitCode.ERROR

    def __init__(self, message: str, issues: list[Issue] | None = None):
        super().__init__(message)
        self.issues = issues or []


class SpecError(PipeCrateError):
    exit_code = ExitCode.VALIDATION


class RegistryError(PipeCrateError):
    exit_code = ExitCode.VALIDATION


class GenerationError(PipeCrateError):
    exit_code = ExitCode.VALIDATION


class RuntimeAdapterError(PipeCrateError):
    exit_code = ExitCode.RUNTIME
