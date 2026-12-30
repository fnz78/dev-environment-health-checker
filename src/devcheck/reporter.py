"""Terminal and structured JSON report renderers for ``devcheck``.

Keeps all report formatting strictly separate from diagnostic execution,
guarantees deterministic ordering and indentation, and applies
defense-in-depth redaction for sensitive detail keys.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from devcheck.exceptions import ReportWriteError
from devcheck.models import CheckStatus, DiagnosticReport, DiagnosticResult

__all__ = [
    "REDACTED_PLACEHOLDER",
    "determine_overall_status",
    "render_json_report",
    "render_terminal_report",
    "write_json_report",
]

REDACTED_PLACEHOLDER = "[REDACTED]"
_STATUS_LABELS: dict[CheckStatus, str] = {
    CheckStatus.PASS: "PASS",
    CheckStatus.WARNING: "WARNING",
    CheckStatus.FAIL: "FAIL",
}
_SENSITIVE_KEY_EXACT = frozenset({"value", "val", "raw", "env_value"})
_SENSITIVE_KEY_PARTS = (
    "secret",
    "password",
    "passwd",
    "token",
    "api_key",
    "apikey",
    "access_key",
    "private_key",
    "credential",
    "auth",
)
_INLINE_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|access[_-]?key|authorization)\s*=\s*\S+"
)


def _validate_report(report: DiagnosticReport) -> None:
    if not isinstance(report, DiagnosticReport):
        raise TypeError(f"Expected DiagnosticReport, got {type(report).__name__}.")


def _sorted_results(report: DiagnosticReport) -> list[DiagnosticResult]:
    """Return report results in a canonical deterministic order."""
    return sorted(
        report.results,
        key=lambda item: (item.name.lower(), item.name, item.status.value, item.message),
    )


def determine_overall_status(report: DiagnosticReport) -> CheckStatus:
    """Compute overall environment status from aggregate report counts."""
    _validate_report(report)
    if report.summary.failed > 0:
        return CheckStatus.FAIL
    if report.summary.warnings > 0:
        return CheckStatus.WARNING
    return CheckStatus.PASS


def _is_sensitive_key(key: str, *, is_env_check: bool) -> bool:
    normalized = key.strip().lower()
    if normalized in {"redacted", "exists", "is_empty", "required", "variable"}:
        return False
    if is_env_check and normalized in _SENSITIVE_KEY_EXACT:
        return True
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def _sanitize_text(text: str) -> str:
    """Mask obvious inline ``key=value`` secret assignments in messages."""
    return _INLINE_SECRET_PATTERN.sub(
        lambda match: f"{match.group(1)}={REDACTED_PLACEHOLDER}",
        text,
    )


def _sanitize_value(value: Any, *, is_env_check: bool) -> Any:
    """Recursively redact sensitive keys in structured detail payloads."""
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if _is_sensitive_key(key_text, is_env_check=is_env_check):
                sanitized[key_text] = REDACTED_PLACEHOLDER
            else:
                sanitized[key_text] = _sanitize_value(item, is_env_check=is_env_check)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_value(item, is_env_check=is_env_check) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_value(item, is_env_check=is_env_check) for item in value]
    if isinstance(value, str):
        return _sanitize_text(value)
    return value


def _serialize_result(result: DiagnosticResult) -> dict[str, Any]:
    is_env_check = result.name.lower().startswith("env:")
    sanitized_details = (
        _sanitize_value(result.details, is_env_check=is_env_check)
        if result.details is not None
        else None
    )
    return {
        "name": result.name,
        "status": result.status.value,
        "message": _sanitize_text(result.message),
        "details": sanitized_details,
    }


def render_terminal_report(report: DiagnosticReport) -> str:
    """Render a deterministic, plain-text human-readable diagnostic report."""
    _validate_report(report)
    ordered = _sorted_results(report)
    overall = determine_overall_status(report)

    lines = [
        "Developer Environment Health Report",
        "===================================",
    ]

    if not ordered:
        lines.append("No diagnostic checks were executed.")
    else:
        for result in ordered:
            badge = f"[{_STATUS_LABELS[result.status]}]"
            safe_message = _sanitize_text(result.message)
            lines.append(f"{badge:<9} {result.name}: {safe_message}")

    summary = report.summary
    lines.extend(
        [
            "",
            "Summary",
            "-------",
            (
                f"Total: {summary.total} | Passed: {summary.passed} | "
                f"Warnings: {summary.warnings} | Failed: {summary.failed}"
            ),
            f"Overall Status: {_STATUS_LABELS[overall]}",
        ]
    )
    return "\n".join(lines) + "\n"


def render_json_report(report: DiagnosticReport, *, indent: int = 2) -> str:
    """Render a deterministic, indented JSON diagnostic report string."""
    _validate_report(report)
    if isinstance(indent, bool) or not isinstance(indent, int) or indent < 0:
        raise ValueError(f"indent must be a non-negative integer, got {indent!r}.")

    ordered = _sorted_results(report)
    overall = determine_overall_status(report)

    payload: dict[str, Any] = {
        "overall_status": overall.value,
        "results": [_serialize_result(item) for item in ordered],
        "summary": report.summary.to_dict(),
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, indent=indent) + "\n"


def write_json_report(
    report: DiagnosticReport,
    output_path: str | Path,
    *,
    indent: int = 2,
) -> Path:
    """Render and write a structured JSON report to ``output_path``.

    Raises:
        ReportWriteError: If the path is invalid, points to a directory, lacks
            permissions, or fails due to any filesystem ``OSError``.
    """
    _validate_report(report)
    if not isinstance(output_path, (str, Path)):
        raise ReportWriteError(
            f"Output path must be a str or Path, got {type(output_path).__name__}."
        )
    text_path = str(output_path).strip()
    if not text_path or "\x00" in text_path:
        raise ReportWriteError("Output path must be non-empty without null bytes.")

    target = Path(text_path).expanduser()
    rendered = render_json_report(report, indent=indent)

    try:
        if target.exists() and target.is_dir():
            raise ReportWriteError(f"Output path is a directory, not a file: '{target}'.")
        target.write_text(rendered, encoding="utf-8", newline="\n")
    except ReportWriteError:
        raise
    except PermissionError as exc:
        raise ReportWriteError(f"Permission denied writing report to '{target}'.") from exc
    except FileNotFoundError as exc:
        raise ReportWriteError(
            f"Parent directory does not exist for report path '{target}'."
        ) from exc
    except OSError as exc:
        raise ReportWriteError(f"Failed to write report to '{target}': {exc}") from exc

    return target
