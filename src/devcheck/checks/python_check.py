"""Python runtime version diagnostic check.

Inspects the currently running Python interpreter (or an injected version
provider for testing) and compares it against a configured minimum version.
This module performs no terminal output and returns a structured
:class:`~devcheck.models.DiagnosticResult`.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from typing import Any

from devcheck.models import CheckStatus, DiagnosticResult

__all__ = [
    "CHECK_NAME",
    "DEFAULT_MIN_VERSION",
    "check_python_version",
    "parse_version",
]

CHECK_NAME = "python_version"
DEFAULT_MIN_VERSION = "3.11.0"

_VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$", re.ASCII)

VersionTuple = tuple[int, int, int]
VersionProvider = Callable[[], Any]


def _is_non_negative_int(value: Any) -> bool:
    """Return True if ``value`` is a non-negative int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def parse_version(value: Any) -> VersionTuple:
    """Normalize a Python version value into a ``(major, minor, micro)`` tuple.

    Accepts:
        - Strings matching ``MAJOR.MINOR`` or ``MAJOR.MINOR.MICRO``.
        - Tuples or lists with at least two non-negative integer components
          (including ``sys.version_info``).

    Raises:
        ValueError: If ``value`` cannot be parsed into a valid version tuple.
    """
    if isinstance(value, str):
        match = _VERSION_PATTERN.fullmatch(value.strip())
        if match is None:
            raise ValueError(
                f"Invalid version string {value!r}; expected 'MAJOR.MINOR' or 'MAJOR.MINOR.MICRO'."
            )
        major = int(match.group(1))
        minor = int(match.group(2))
        micro = int(match.group(3)) if match.group(3) is not None else 0
        return (major, minor, micro)

    if isinstance(value, (tuple, list)):
        if len(value) < 2:
            raise ValueError(
                f"Invalid version sequence {value!r}; expected at least 2 integer components."
            )
        components = value[:3]
        if not all(_is_non_negative_int(part) for part in components):
            raise ValueError(
                f"Invalid version sequence {value!r}; components must be non-negative integers."
            )
        major = int(components[0])
        minor = int(components[1])
        micro = int(components[2]) if len(components) == 3 else 0
        return (major, minor, micro)

    raise ValueError(
        f"Unsupported version input type {type(value).__name__}; expected str, tuple, or list."
    )


def _format_version(version: VersionTuple) -> str:
    """Format a normalized version tuple as ``MAJOR.MINOR.MICRO``."""
    return f"{version[0]}.{version[1]}.{version[2]}"


def _default_version_provider() -> Any:
    """Return the active interpreter's ``sys.version_info``."""
    return sys.version_info


def check_python_version(
    min_version: Any = DEFAULT_MIN_VERSION,
    *,
    version_provider: VersionProvider | None = None,
) -> DiagnosticResult:
    """Check whether the running Python version meets ``min_version``.

    Args:
        min_version: Minimum required Python version (e.g., ``"3.11.0"``,
            ``"3.11"``, or ``(3, 11, 0)``).
        version_provider: Optional zero-argument callable returning the
            detected Python version (defaults to reading ``sys.version_info``
            at call time).

    Returns:
        A :class:`DiagnosticResult` with status ``pass`` when the detected
        version is greater than or equal to ``min_version``, or ``fail`` when
        it is older or when either version input is invalid/unreadable.
    """
    provider = _default_version_provider if version_provider is None else version_provider

    try:
        required = parse_version(min_version)
    except ValueError as exc:
        return DiagnosticResult(
            name=CHECK_NAME,
            status=CheckStatus.FAIL,
            message=f"Invalid minimum Python version configuration: {exc}",
            details={
                "detected_version": None,
                "min_version": str(min_version),
                "supported": False,
                "error": str(exc),
            },
        )

    required_text = _format_version(required)

    try:
        raw_detected = provider()
    except Exception as exc:
        return DiagnosticResult(
            name=CHECK_NAME,
            status=CheckStatus.FAIL,
            message=f"Failed to detect Python version: {exc}",
            details={
                "detected_version": None,
                "min_version": required_text,
                "supported": False,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )

    try:
        detected = parse_version(raw_detected)
    except ValueError as exc:
        return DiagnosticResult(
            name=CHECK_NAME,
            status=CheckStatus.FAIL,
            message=f"Unexpected Python version input: {exc}",
            details={
                "detected_version": repr(raw_detected),
                "min_version": required_text,
                "supported": False,
                "error": str(exc),
            },
        )

    detected_text = _format_version(detected)
    is_supported = detected >= required

    if is_supported:
        return DiagnosticResult(
            name=CHECK_NAME,
            status=CheckStatus.PASS,
            message=f"Python {detected_text} meets minimum required version {required_text}.",
            details={
                "detected_version": detected_text,
                "min_version": required_text,
                "supported": True,
            },
        )

    return DiagnosticResult(
        name=CHECK_NAME,
        status=CheckStatus.FAIL,
        message=(
            f"Python {detected_text} is unsupported; minimum required version is {required_text}."
        ),
        details={
            "detected_version": detected_text,
            "min_version": required_text,
            "supported": False,
        },
    )
