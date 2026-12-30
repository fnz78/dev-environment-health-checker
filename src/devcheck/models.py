"""Immutable diagnostic result and report summary models.

These models are intentionally free of terminal formatting (such as ANSI color
codes or icons) and guarantee stable field names and deterministic JSON output.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

__all__ = [
    "CheckStatus",
    "DiagnosticReport",
    "DiagnosticResult",
    "ReportSummary",
]


class CheckStatus(StrEnum):
    """Supported outcomes for an individual diagnostic check."""

    PASS = "pass"
    WARNING = "warning"
    FAIL = "fail"


def _normalize_status(status: CheckStatus | str) -> CheckStatus:
    """Validate and coerce a status value into :class:`CheckStatus`.

    Raises:
        ValueError: If ``status`` is not a supported :class:`CheckStatus` member
            or matching lowercase status string.
    """
    if isinstance(status, CheckStatus):
        return status
    if isinstance(status, str):
        try:
            return CheckStatus(status)
        except ValueError:
            pass
    valid = ", ".join(member.value for member in CheckStatus)
    raise ValueError(f"Invalid status {status!r}; expected one of: {valid}.")


def _normalize_details(details: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Validate and copy optional check details into a plain dict."""
    if details is None:
        return None
    if not isinstance(details, Mapping):
        raise TypeError(f"details must be a mapping or None, got {type(details).__name__}.")
    return deepcopy(dict(details))


@dataclass(frozen=True, slots=True)
class DiagnosticResult:
    """Structured result emitted by a single diagnostic check.

    Attributes:
        name: Stable, non-empty identifier/name for the diagnostic check.
        status: Outcome status (``pass``, ``warning``, or ``fail``).
        message: Plain-text human-readable summary without terminal formatting.
        details: Optional mapping of structured metadata for machine consumption.
    """

    name: str
    status: CheckStatus
    message: str
    details: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string.")
        if not isinstance(self.message, str):
            raise TypeError(f"message must be a string, got {type(self.message).__name__}.")
        object.__setattr__(self, "status", _normalize_status(self.status))
        object.__setattr__(self, "details", _normalize_details(self.details))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary with stable field names."""
        return {
            "name": self.name,
            "status": self.status.value,
            "message": self.message,
            "details": deepcopy(self.details) if self.details is not None else None,
        }

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize this result to a deterministic JSON string."""
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False, indent=indent)


@dataclass(frozen=True, slots=True)
class ReportSummary:
    """Aggregate status counts across a collection of diagnostic results."""

    total: int
    passed: int
    warnings: int
    failed: int

    def __post_init__(self) -> None:
        for field_name in ("total", "passed", "warnings", "failed"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer, got {value!r}.")
        expected_total = self.passed + self.warnings + self.failed
        if self.total != expected_total:
            raise ValueError(
                f"total ({self.total}) must equal passed + warnings + failed ({expected_total})."
            )

    @classmethod
    def from_results(cls, results: Sequence[DiagnosticResult]) -> ReportSummary:
        """Compute summary counts from a sequence of :class:`DiagnosticResult` objects."""
        passed = 0
        warnings = 0
        failed = 0
        for result in results:
            if result.status is CheckStatus.PASS:
                passed += 1
            elif result.status is CheckStatus.WARNING:
                warnings += 1
            elif result.status is CheckStatus.FAIL:
                failed += 1
            else:  # pragma: no cover - defensive guard for future enum members
                raise ValueError(f"Unsupported status: {result.status!r}.")
        return cls(
            total=passed + warnings + failed,
            passed=passed,
            warnings=warnings,
            failed=failed,
        )

    def to_dict(self) -> dict[str, int]:
        """Return a JSON-serializable dictionary with stable field names."""
        return {
            "total": self.total,
            "passed": self.passed,
            "warnings": self.warnings,
            "failed": self.failed,
        }

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize this summary to a deterministic JSON string."""
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False, indent=indent)


@dataclass(frozen=True, slots=True)
class DiagnosticReport:
    """Complete, deterministic output produced by the diagnostic runner."""

    results: tuple[DiagnosticResult, ...]
    summary: ReportSummary

    def __post_init__(self) -> None:
        normalized = tuple(self.results)
        if not all(isinstance(item, DiagnosticResult) for item in normalized):
            raise TypeError("results must contain only DiagnosticResult instances.")
        object.__setattr__(self, "results", normalized)
        expected = ReportSummary.from_results(normalized)
        if self.summary != expected:
            raise ValueError(
                f"summary {self.summary!r} does not match results summary {expected!r}."
            )

    @classmethod
    def from_results(cls, results: Sequence[DiagnosticResult]) -> DiagnosticReport:
        """Construct a report and compute its summary from ``results``."""
        normalized = tuple(results)
        return cls(results=normalized, summary=ReportSummary.from_results(normalized))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary with stable field names."""
        return {
            "results": [item.to_dict() for item in self.results],
            "summary": self.summary.to_dict(),
        }

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize this report to a deterministic JSON string."""
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False, indent=indent)
