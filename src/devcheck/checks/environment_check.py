"""Environment variable diagnostic check.

Verifies presence and non-emptiness of required and optional environment
variables without ever recording, logging, or exposing their values.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

from devcheck.models import CheckStatus, DiagnosticResult

__all__ = [
    "CHECK_PREFIX",
    "check_environment_variable",
    "check_environment_variables",
]

CHECK_PREFIX = "env"


def _validate_var_name(name: Any) -> str:
    """Validate an environment variable name without touching any values."""
    if not isinstance(name, str):
        raise ValueError(f"Environment variable name must be a string, got {type(name).__name__}.")
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Environment variable name must not be empty.")
    if "=" in cleaned or "\x00" in cleaned:
        raise ValueError("Environment variable name must not contain '=' or null bytes.")
    return cleaned


def _result_name(var_name: str) -> str:
    """Build a deterministic check name for an environment variable."""
    return f"{CHECK_PREFIX}:{var_name}"


def check_environment_variable(
    name: Any,
    *,
    required: bool = True,
    env: Mapping[str, str] | None = None,
) -> DiagnosticResult:
    """Check whether a single environment variable is set and non-empty.

    The variable's value is never included in the returned message, details,
    or any exception. Whitespace-only values are treated as empty.

    Args:
        name: Environment variable name to inspect.
        required: When ``True``, missing or empty values yield ``fail``.
            When ``False``, missing or empty values yield ``warning``.
        env: Optional mapping to inspect instead of ``os.environ`` (read at
            call time when omitted so ``monkeypatch.setenv`` works).

    Returns:
        A :class:`DiagnosticResult` with redacted presence metadata only.
    """
    try:
        var_name = _validate_var_name(name)
    except ValueError as exc:
        return DiagnosticResult(
            name=f"{CHECK_PREFIX}:<invalid>",
            status=CheckStatus.FAIL,
            message=f"Invalid environment variable configuration: {exc}",
            details={
                "variable": None,
                "required": bool(required),
                "exists": False,
                "is_empty": None,
                "redacted": True,
                "error": str(exc),
            },
        )

    environ = os.environ if env is None else env
    result_name = _result_name(var_name)
    exists = var_name in environ

    if not exists:
        status = CheckStatus.FAIL if required else CheckStatus.WARNING
        label = "Required" if required else "Optional"
        return DiagnosticResult(
            name=result_name,
            status=status,
            message=f"{label} environment variable '{var_name}' is not set.",
            details={
                "variable": var_name,
                "required": required,
                "exists": False,
                "is_empty": None,
                "redacted": True,
            },
        )

    raw_value = environ[var_name]
    is_empty = (not isinstance(raw_value, str)) or (raw_value.strip() == "")

    if is_empty:
        status = CheckStatus.FAIL if required else CheckStatus.WARNING
        label = "Required" if required else "Optional"
        return DiagnosticResult(
            name=result_name,
            status=status,
            message=f"{label} environment variable '{var_name}' is set but empty.",
            details={
                "variable": var_name,
                "required": required,
                "exists": True,
                "is_empty": True,
                "redacted": True,
            },
        )

    label = "Required" if required else "Optional"
    return DiagnosticResult(
        name=result_name,
        status=CheckStatus.PASS,
        message=f"{label} environment variable '{var_name}' is set (value redacted).",
        details={
            "variable": var_name,
            "required": required,
            "exists": True,
            "is_empty": False,
            "redacted": True,
        },
    )


def check_environment_variables(
    required: Sequence[str] = (),
    optional: Sequence[str] = (),
    *,
    env: Mapping[str, str] | None = None,
) -> list[DiagnosticResult]:
    """Check multiple required and optional environment variables deterministically.

    If the same variable name appears in both ``required`` and ``optional``,
    ``required`` takes precedence and the variable is reported once.
    """
    seen: set[str] = set()
    results: list[DiagnosticResult] = []

    for var_name in required:
        key = var_name.strip() if isinstance(var_name, str) else repr(var_name)
        if key in seen:
            continue
        seen.add(key)
        results.append(check_environment_variable(var_name, required=True, env=env))

    for var_name in optional:
        key = var_name.strip() if isinstance(var_name, str) else repr(var_name)
        if key in seen:
            continue
        seen.add(key)
        results.append(check_environment_variable(var_name, required=False, env=env))

    return sorted(results, key=lambda item: item.name)
