"""Central deterministic diagnostic runner for ``devcheck``.

Orchestrates all enabled diagnostic checks from a validated :class:`AppConfig`,
isolates unexpected per-check failures so independent checks continue running,
computes aggregate counts, and returns a :class:`DiagnosticReport` without
performing terminal printing or JSON serialization.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from devcheck.checks.config_files import check_config_file
from devcheck.checks.disk_check import DiskUsageProvider, check_disk_space
from devcheck.checks.environment_check import check_environment_variable
from devcheck.checks.executables import check_executable_path
from devcheck.checks.python_check import (
    CHECK_NAME as PYTHON_CHECK_NAME,
)
from devcheck.checks.python_check import (
    VersionProvider,
    check_python_version,
    parse_version,
)
from devcheck.checks.tools_check import SubprocessRunner, WhichFunc, check_tool
from devcheck.config import AppConfig
from devcheck.exceptions import ConfigValidationError
from devcheck.models import CheckStatus, DiagnosticReport, DiagnosticResult

__all__ = [
    "CheckDependencies",
    "NamedCheck",
    "run_diagnostics",
]

NamedCheck = tuple[str, Callable[[], DiagnosticResult]]


@dataclass(frozen=True, slots=True)
class CheckDependencies:
    """Injectable providers used by the runner for deterministic, isolated testing."""

    version_provider: VersionProvider | None = None
    disk_usage_provider: DiskUsageProvider | None = None
    env: Mapping[str, str] | None = None
    which_func: WhichFunc | None = None
    command_runner: SubprocessRunner | None = None
    extra_checks: tuple[NamedCheck, ...] = ()


def _execute_safely(
    check_name: str,
    check_fn: Callable[[], DiagnosticResult],
    *,
    redact_exception_message: bool = False,
) -> DiagnosticResult:
    """Run one check callable and convert unexpected errors into a FAIL result."""
    try:
        result = check_fn()
    except Exception as exc:
        error_type = type(exc).__name__
        if redact_exception_message:
            message = f"Unexpected error during '{check_name}' ({error_type}; details redacted)."
            details: dict[str, object] = {
                "error_type": error_type,
                "redacted": True,
                "unexpected": True,
            }
        else:
            message = f"Unexpected error during '{check_name}': {error_type}: {exc}"
            details = {
                "error_type": error_type,
                "error": str(exc),
                "unexpected": True,
            }
        return DiagnosticResult(
            name=check_name,
            status=CheckStatus.FAIL,
            message=message,
            details=details,
        )

    if not isinstance(result, DiagnosticResult):
        return DiagnosticResult(
            name=check_name,
            status=CheckStatus.FAIL,
            message=(
                f"Check '{check_name}' returned unexpected type "
                f"{type(result).__name__}; expected DiagnosticResult."
            ),
            details={
                "error_type": "TypeError",
                "returned_type": type(result).__name__,
                "unexpected": True,
            },
        )
    return result


def _run_python_check(config: AppConfig, deps: CheckDependencies) -> DiagnosticResult:
    """Run the Python version check, enforcing optional ``max_version`` if configured."""
    result = check_python_version(
        min_version=config.python.min_version,
        version_provider=deps.version_provider,
    )
    if (
        result.status is CheckStatus.PASS
        and config.python.max_version is not None
        and result.details is not None
    ):
        detected_text = result.details.get("detected_version")
        if isinstance(detected_text, str):
            detected = parse_version(detected_text)
            maximum = parse_version(config.python.max_version)
            max_text = f"{maximum[0]}.{maximum[1]}.{maximum[2]}"
            details = dict(result.details)
            details["max_version"] = max_text
            if detected > maximum:
                details["supported"] = False
                return DiagnosticResult(
                    name=result.name,
                    status=CheckStatus.FAIL,
                    message=(
                        f"Python {detected_text} exceeds maximum supported version {max_text}."
                    ),
                    details=details,
                )
            return DiagnosticResult(
                name=result.name,
                status=CheckStatus.PASS,
                message=(
                    f"Python {detected_text} is within supported range "
                    f"{details['min_version']} to {max_text}."
                ),
                details=details,
            )
    return result


def _build_env_plan(required: Sequence[str], optional: Sequence[str]) -> list[tuple[str, bool]]:
    """Return deduplicated, sorted ``(var_name, required)`` tuples with required precedence."""
    seen: dict[str, bool] = {}
    for var_name in required:
        key = var_name.strip() if isinstance(var_name, str) else repr(var_name)
        seen[key] = True
    for var_name in optional:
        key = var_name.strip() if isinstance(var_name, str) else repr(var_name)
        seen.setdefault(key, False)
    return sorted(seen.items(), key=lambda pair: pair[0])


def run_diagnostics(
    config: AppConfig,
    *,
    dependencies: CheckDependencies | None = None,
) -> DiagnosticReport:
    """Execute all configured diagnostic checks in a deterministic order.

    Order of execution:
        1. Python interpreter version check.
        2. Disk space checks (sorted by path).
        3. Environment variable checks (sorted by name; required precedence).
        4. Developer tool checks (sorted case-insensitively by tool name).
        5. Configured config-file checks (sorted by path).
        6. Configured executable path checks (sorted by label).
        7. Optional injected ``extra_checks`` (sorted by name).

    Args:
        config: Validated :class:`AppConfig` instance.
        dependencies: Optional :class:`CheckDependencies` for isolated testing.

    Raises:
        ConfigValidationError: If ``config`` is not an :class:`AppConfig`.
    """
    if not isinstance(config, AppConfig):
        raise ConfigValidationError(
            f"run_diagnostics requires a validated AppConfig, got {type(config).__name__}."
        )

    deps = CheckDependencies() if dependencies is None else dependencies
    results: list[DiagnosticResult] = []

    # 1. Python check
    results.append(
        _execute_safely(
            PYTHON_CHECK_NAME,
            lambda: _run_python_check(config, deps),
        )
    )

    # 2. Disk checks (sorted by display path)
    for target in sorted(config.disk_paths, key=lambda item: str(item.path)):
        check_name = f"disk_space:{str(target.path).strip()}"
        results.append(
            _execute_safely(
                check_name,
                lambda t=target: check_disk_space(
                    t.path,
                    min_free_gb=t.min_free_gb,
                    disk_usage_provider=deps.disk_usage_provider,
                ),
            )
        )

    # 3. Environment variable checks (sorted, deduplicated, redacted exceptions)
    for var_name, is_required in _build_env_plan(config.env.required, config.env.optional):
        check_name = f"env:{var_name}"
        results.append(
            _execute_safely(
                check_name,
                lambda v=var_name, req=is_required: check_environment_variable(
                    v,
                    required=req,
                    env=deps.env,
                ),
                redact_exception_message=True,
            )
        )

    # 4. Developer tool checks (sorted case-insensitively by tool name)
    for spec in sorted(config.tools, key=lambda item: item.name.lower()):
        check_name = f"tool:{spec.name}"
        results.append(
            _execute_safely(
                check_name,
                lambda s=spec: check_tool(
                    s,
                    which_func=deps.which_func,
                    runner=deps.command_runner,
                ),
            )
        )

    # 5. Config file checks (sorted by path)
    for cfg_target in sorted(config.config_files, key=lambda item: item.path):
        check_name = f"config_file:{cfg_target.path}"
        results.append(
            _execute_safely(
                check_name,
                lambda t=cfg_target: check_config_file(
                    t.path,
                    file_format=t.format,
                    required=t.required,
                ),
            )
        )

    # 6. Executable path checks (sorted by name)
    for exe_target in sorted(config.executables, key=lambda item: item.name.lower()):
        check_name = f"executable:{exe_target.name}"
        results.append(
            _execute_safely(
                check_name,
                lambda t=exe_target: check_executable_path(
                    t.name,
                    t.path,
                    required=t.required,
                ),
            )
        )

    # 7. Optional injected extra checks (sorted by name)
    for extra_name, extra_fn in sorted(deps.extra_checks, key=lambda pair: pair[0]):
        results.append(_execute_safely(extra_name, extra_fn))

    return DiagnosticReport.from_results(results)
