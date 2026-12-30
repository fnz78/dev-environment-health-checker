"""Configuration file existence and syntax diagnostic check."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

from devcheck.models import CheckStatus, DiagnosticResult

__all__ = [
    "CHECK_PREFIX",
    "check_config_file",
]

CHECK_PREFIX = "config_file"


def check_config_file(
    raw_path: str,
    *,
    file_format: str | None = None,
    required: bool = True,
) -> DiagnosticResult:
    """Validate that a configured file exists and optionally parses cleanly."""
    name = f"{CHECK_PREFIX}:{raw_path}"
    target = Path(os.path.expandvars(os.path.expanduser(raw_path)))
    missing_status = CheckStatus.FAIL if required else CheckStatus.WARNING
    label = "Required" if required else "Optional"

    try:
        exists = target.exists()
    except OSError as exc:
        return DiagnosticResult(
            name=name,
            status=CheckStatus.FAIL,
            message=f"Unable to access config file '{raw_path}': {exc}",
            details={
                "path": raw_path,
                "format": file_format,
                "required": required,
                "exists": False,
            },
        )

    if not exists:
        return DiagnosticResult(
            name=name,
            status=missing_status,
            message=f"{label} config file '{raw_path}' does not exist.",
            details={
                "path": raw_path,
                "format": file_format,
                "required": required,
                "exists": False,
            },
        )

    if not target.is_file():
        return DiagnosticResult(
            name=name,
            status=CheckStatus.FAIL,
            message=f"Configured path '{raw_path}' is not a regular file.",
            details={"path": raw_path, "format": file_format, "required": required, "exists": True},
        )

    if file_format is None:
        return DiagnosticResult(
            name=name,
            status=CheckStatus.PASS,
            message=f"{label} config file '{raw_path}' exists.",
            details={"path": raw_path, "format": None, "required": required, "exists": True},
        )

    try:
        raw_bytes = target.read_bytes()
        text = raw_bytes.decode("utf-8")
        if file_format == "toml":
            tomllib.loads(text)
        elif file_format == "json":
            json.loads(text)
        else:
            return DiagnosticResult(
                name=name,
                status=CheckStatus.FAIL,
                message=f"Unsupported config file format '{file_format}' for '{raw_path}'.",
                details={
                    "path": raw_path,
                    "format": file_format,
                    "required": required,
                    "exists": True,
                    "valid": False,
                },
            )
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, json.JSONDecodeError) as exc:
        return DiagnosticResult(
            name=name,
            status=CheckStatus.FAIL,
            message=f"Config file '{raw_path}' failed {file_format} validation: {exc}",
            details={
                "path": raw_path,
                "format": file_format,
                "required": required,
                "exists": True,
                "valid": False,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )

    return DiagnosticResult(
        name=name,
        status=CheckStatus.PASS,
        message=f"{label} config file '{raw_path}' is valid {file_format.upper()}.",
        details={
            "path": raw_path,
            "format": file_format,
            "required": required,
            "exists": True,
            "valid": True,
        },
    )
