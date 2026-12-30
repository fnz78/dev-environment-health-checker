"""Disk space availability diagnostic check.

Inspects available disk space at configurable filesystem paths using
``shutil.disk_usage`` (or an injected provider for isolated testing).
Supports Windows, Linux, and macOS paths without hardcoded system locations
and never prints directly to the terminal.
"""

from __future__ import annotations

import math
import os
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from devcheck.models import CheckStatus, DiagnosticResult

__all__ = [
    "CHECK_PREFIX",
    "DEFAULT_MIN_FREE_GB",
    "DiskCheckTarget",
    "check_disk_space",
    "check_disk_spaces",
]

CHECK_PREFIX = "disk_space"
DEFAULT_MIN_FREE_GB = 2.0
_BYTES_PER_GIB = 1024**3


class _UsageLike(NamedTuple):
    total: int
    used: int
    free: int


DiskUsageProvider = Callable[[Path], Any]


@dataclass(frozen=True, slots=True)
class DiskCheckTarget:
    """Configuration for a single disk-space diagnostic target."""

    path: str | Path
    min_free_gb: float = DEFAULT_MIN_FREE_GB


def _default_disk_usage(path: Path) -> Any:
    """Delegate to ``shutil.disk_usage`` at call time for monkeypatch support."""
    return shutil.disk_usage(path)


def _validate_threshold_gb(min_free_gb: Any) -> float:
    """Validate that ``min_free_gb`` is a finite non-negative number."""
    if isinstance(min_free_gb, bool) or not isinstance(min_free_gb, (int, float)):
        raise ValueError(f"min_free_gb must be a non-negative number, got {min_free_gb!r}.")
    value = float(min_free_gb)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"min_free_gb must be finite and non-negative, got {min_free_gb!r}.")
    return value


def _normalize_target_path(raw_path: Any) -> tuple[str, Path]:
    """Validate and expand a configured filesystem path.

    Returns:
        A tuple of ``(display_path, expanded_path)``.

    Raises:
        ValueError: If ``raw_path`` is empty, not a ``str``/``Path``, or
            contains null bytes.
    """
    if not isinstance(raw_path, (str, Path)):
        raise ValueError(f"Disk check path must be a str or Path, got {type(raw_path).__name__}.")
    text = str(raw_path).strip()
    if not text:
        raise ValueError("Disk check path must not be empty.")
    if "\x00" in text:
        raise ValueError("Disk check path must not contain null bytes.")
    expanded = Path(os.path.expandvars(os.path.expanduser(text)))
    return text, expanded


def _bytes_to_gib(byte_count: int) -> float:
    """Convert raw bytes to GiB rounded to two decimal places for reporting."""
    return round(byte_count / _BYTES_PER_GIB, 2)


def _result_name(display_path: str) -> str:
    """Build a deterministic check name for a disk target."""
    return f"{CHECK_PREFIX}:{display_path}"


def _extract_usage(raw_usage: Any) -> _UsageLike:
    """Extract and validate ``(total, used, free)`` byte counts."""
    try:
        total, used, free = raw_usage.total, raw_usage.used, raw_usage.free
    except AttributeError as exc:
        raise ValueError("Disk usage result must expose total, used, and free attributes.") from exc
    for label, value in (("total", total), ("used", used), ("free", free)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Disk usage '{label}' must be a non-negative integer, got {value!r}.")
    return _UsageLike(total=total, used=used, free=free)


def check_disk_space(
    path: Any,
    min_free_gb: Any = DEFAULT_MIN_FREE_GB,
    *,
    disk_usage_provider: DiskUsageProvider | None = None,
) -> DiagnosticResult:
    """Inspect available disk space for a single configured path.

    Args:
        path: Filesystem path (relative, absolute, ``~``, or containing env
            vars) to inspect on Windows, Linux, or macOS.
        min_free_gb: Minimum required free space in GiB (1024^3 bytes).
        disk_usage_provider: Optional callable accepting a :class:`Path` and
            returning an object with ``total``, ``used``, and ``free`` byte
            attributes. Defaults to calling ``shutil.disk_usage`` at call time.

    Returns:
        A :class:`DiagnosticResult` reporting total, used, and free space or
        a structured failure when the path is invalid, missing, inaccessible,
        or below the configured threshold.
    """
    provider = _default_disk_usage if disk_usage_provider is None else disk_usage_provider

    try:
        display_path, expanded_path = _normalize_target_path(path)
    except ValueError as exc:
        safe_name = f"{CHECK_PREFIX}:<invalid>"
        return DiagnosticResult(
            name=safe_name,
            status=CheckStatus.FAIL,
            message=f"Invalid disk check path configuration: {exc}",
            details={
                "path": repr(path),
                "error": str(exc),
            },
        )

    result_name = _result_name(display_path)

    try:
        threshold_gb = _validate_threshold_gb(min_free_gb)
    except ValueError as exc:
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.FAIL,
            message=f"Invalid disk threshold configuration for '{display_path}': {exc}",
            details={
                "path": display_path,
                "min_free_gb": repr(min_free_gb),
                "error": str(exc),
            },
        )

    try:
        raw_usage = provider(expanded_path)
        usage = _extract_usage(raw_usage)
    except FileNotFoundError as exc:
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.FAIL,
            message=f"Disk check path does not exist: '{display_path}'.",
            details={
                "path": display_path,
                "min_free_gb": threshold_gb,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )
    except PermissionError as exc:
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.FAIL,
            message=f"Permission denied accessing disk path '{display_path}'.",
            details={
                "path": display_path,
                "min_free_gb": threshold_gb,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )
    except (OSError, ValueError) as exc:
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.FAIL,
            message=f"Unable to inspect disk space for '{display_path}': {exc}",
            details={
                "path": display_path,
                "min_free_gb": threshold_gb,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )

    required_bytes = int(threshold_gb * _BYTES_PER_GIB)
    total_gb = _bytes_to_gib(usage.total)
    used_gb = _bytes_to_gib(usage.used)
    free_gb = _bytes_to_gib(usage.free)
    has_sufficient_space = usage.free >= required_bytes

    details: dict[str, Any] = {
        "path": display_path,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "total_gb": total_gb,
        "used_gb": used_gb,
        "free_gb": free_gb,
        "min_free_gb": threshold_gb,
        "sufficient": has_sufficient_space,
    }

    if has_sufficient_space:
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.PASS,
            message=(
                f"Disk space at '{display_path}': {free_gb:.2f} GiB free "
                f"(used {used_gb:.2f} GiB / total {total_gb:.2f} GiB; "
                f"minimum {threshold_gb:.2f} GiB)."
            ),
            details=details,
        )

    return DiagnosticResult(
        name=result_name,
        status=CheckStatus.FAIL,
        message=(
            f"Insufficient disk space at '{display_path}': {free_gb:.2f} GiB free "
            f"is below minimum {threshold_gb:.2f} GiB "
            f"(used {used_gb:.2f} GiB / total {total_gb:.2f} GiB)."
        ),
        details=details,
    )


def check_disk_spaces(
    targets: Sequence[DiskCheckTarget],
    *,
    disk_usage_provider: DiskUsageProvider | None = None,
) -> list[DiagnosticResult]:
    """Check disk space across multiple configured targets in deterministic order."""
    results = [
        check_disk_space(
            target.path,
            min_free_gb=target.min_free_gb,
            disk_usage_provider=disk_usage_provider,
        )
        for target in targets
    ]
    return sorted(results, key=lambda item: item.name)
