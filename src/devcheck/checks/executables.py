"""Configured executable path diagnostic check."""

from __future__ import annotations

import os
from pathlib import Path

from devcheck.models import CheckStatus, DiagnosticResult

__all__ = [
    "CHECK_PREFIX",
    "check_executable_path",
]

CHECK_PREFIX = "executable"


def check_executable_path(
    label: str,
    raw_path: str,
    *,
    required: bool = True,
) -> DiagnosticResult:
    """Validate that an explicit executable path exists, is a file, and is executable."""
    name = f"{CHECK_PREFIX}:{label}"
    target = Path(os.path.expandvars(os.path.expanduser(raw_path)))
    missing_status = CheckStatus.FAIL if required else CheckStatus.WARNING
    role = "Required" if required else "Optional"

    try:
        exists = target.exists()
    except OSError as exc:
        return DiagnosticResult(
            name=name,
            status=CheckStatus.FAIL,
            message=f"Unable to access executable '{label}' at '{raw_path}': {exc}",
            details={
                "name": label,
                "path": raw_path,
                "required": required,
                "exists": False,
                "executable": False,
            },
        )

    if not exists:
        return DiagnosticResult(
            name=name,
            status=missing_status,
            message=f"{role} executable '{label}' does not exist at '{raw_path}'.",
            details={
                "name": label,
                "path": raw_path,
                "required": required,
                "exists": False,
                "executable": False,
            },
        )

    if not target.is_file():
        return DiagnosticResult(
            name=name,
            status=CheckStatus.FAIL,
            message=f"Configured executable '{label}' at '{raw_path}' is not a file.",
            details={
                "name": label,
                "path": raw_path,
                "required": required,
                "exists": True,
                "executable": False,
            },
        )

    if not os.access(target, os.X_OK):
        return DiagnosticResult(
            name=name,
            status=CheckStatus.FAIL,
            message=f"Configured executable '{label}' at '{raw_path}' is not executable.",
            details={
                "name": label,
                "path": raw_path,
                "required": required,
                "exists": True,
                "executable": False,
            },
        )

    return DiagnosticResult(
        name=name,
        status=CheckStatus.PASS,
        message=f"{role} executable '{label}' is available at '{raw_path}'.",
        details={
            "name": label,
            "path": raw_path,
            "required": required,
            "exists": True,
            "executable": True,
        },
    )
