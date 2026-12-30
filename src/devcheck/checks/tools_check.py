"""Developer tools diagnostic check.

Detects configured developer tools (Git, Docker, Node.js, npm, or custom
tools) via ``shutil.which`` or explicit executable paths, and retrieves
version information using safe subprocess execution without ``shell=True``.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from devcheck.models import CheckStatus, DiagnosticResult

__all__ = [
    "CHECK_PREFIX",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_TOOLS",
    "ToolSpec",
    "check_tool",
    "check_tools",
]

CHECK_PREFIX = "tool"
DEFAULT_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Configuration describing a developer tool to detect and inspect."""

    name: str
    command: str
    version_args: tuple[str, ...] = ("--version",)
    required: bool = False
    executable_path: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS


DEFAULT_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(name="git", command="git", version_args=("--version",), required=True),
    ToolSpec(name="docker", command="docker", version_args=("--version",), required=False),
    ToolSpec(name="node", command="node", version_args=("--version",), required=False),
    ToolSpec(name="npm", command="npm", version_args=("--version",), required=False),
)

WhichFunc = Callable[[str], str | None]
SubprocessRunner = Callable[..., subprocess.CompletedProcess[str]]


def _default_which(command: str) -> str | None:
    """Delegate to ``shutil.which`` at call time for monkeypatch support."""
    return shutil.which(command)


def _default_runner(
    args: Sequence[str],
    *,
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Execute a tool command safely without a shell and with a timeout."""
    return subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )


def _result_name(tool_name: str) -> str:
    """Build a deterministic check name for a tool."""
    return f"{CHECK_PREFIX}:{tool_name}"


def _validate_spec(spec: ToolSpec) -> None:
    """Validate a :class:`ToolSpec` configuration."""
    if not isinstance(spec.name, str) or not spec.name.strip():
        raise ValueError("Tool name must be a non-empty string.")
    if not isinstance(spec.command, str) or not spec.command.strip():
        raise ValueError("Tool command must be a non-empty string.")
    if "\x00" in spec.command:
        raise ValueError("Tool command must not contain null bytes.")
    if (
        isinstance(spec.timeout_seconds, bool)
        or not isinstance(spec.timeout_seconds, (int, float))
        or not math.isfinite(float(spec.timeout_seconds))
        or float(spec.timeout_seconds) <= 0.0
    ):
        raise ValueError(
            f"timeout_seconds must be a positive finite number, got {spec.timeout_seconds!r}."
        )
    if any(not isinstance(arg, str) or "\x00" in arg for arg in spec.version_args):
        raise ValueError("version_args must contain strings without null bytes.")


def _validate_configured_executable(raw_path: str) -> tuple[str | None, str | None]:
    """Validate an explicitly configured executable path.

    Returns:
        ``(resolved_path, None)`` when valid and executable, or
        ``(None, error_reason)`` when invalid.
    """
    cleaned = raw_path.strip()
    if not cleaned:
        return None, "Configured executable path must not be empty."
    if "\x00" in cleaned:
        return None, "Configured executable path must not contain null bytes."

    candidate = Path(os.path.expandvars(os.path.expanduser(cleaned)))
    try:
        if not candidate.exists():
            return None, f"Configured executable path does not exist: '{cleaned}'."
        if not candidate.is_file():
            return None, f"Configured executable path is not a file: '{cleaned}'."
        if not os.access(candidate, os.X_OK):
            return None, f"Configured executable path is not executable: '{cleaned}'."
    except OSError as exc:
        return None, f"Unable to access configured executable path '{cleaned}': {exc}"

    return str(candidate), None


def _extract_version_line(stdout: str | None, stderr: str | None) -> str | None:
    """Return the first non-empty output line describing the tool version."""
    for stream in (stdout, stderr):
        if not stream:
            continue
        for line in stream.splitlines():
            stripped = line.strip()
            if stripped:
                return stripped
    return None


def _run_version_probe(
    executable: str,
    spec: ToolSpec,
    runner: SubprocessRunner,
) -> tuple[str | None, str | None]:
    """Probe the version of a detected tool safely.

    Returns:
        ``(version_string, None)`` on success or ``(None, error_reason)`` when
        version retrieval fails or times out.
    """
    if not spec.version_args:
        return None, None

    command_args = [executable, *spec.version_args]
    try:
        completed = runner(command_args, timeout=float(spec.timeout_seconds))
    except subprocess.TimeoutExpired:
        return (
            None,
            f"Version command timed out after {float(spec.timeout_seconds):g}s.",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"Version command failed to execute: {type(exc).__name__}: {exc}"

    if completed.returncode != 0:
        err_line = _extract_version_line(completed.stderr, completed.stdout)
        detail = f": {err_line}" if err_line else ""
        return None, f"Version command exited with code {completed.returncode}{detail}."

    version = _extract_version_line(completed.stdout, completed.stderr)
    return version, None


def check_tool(
    spec: ToolSpec,
    *,
    which_func: WhichFunc | None = None,
    runner: SubprocessRunner | None = None,
) -> DiagnosticResult:
    """Detect a single configured developer tool and probe its version.

    Args:
        spec: Tool configuration describing name, command, optional explicit
            executable path, version arguments, timeout, and requirement flag.
        which_func: Optional replacement for ``shutil.which``.
        runner: Optional callable accepting ``(args, timeout=...)`` and
            returning a ``subprocess.CompletedProcess[str]``. Defaults to a
            safe ``subprocess.run(..., shell=False)`` wrapper.

    Returns:
        A :class:`DiagnosticResult` distinguishing installed, missing,
        invalid-path, and version-probe-error outcomes without raising.
    """
    try:
        _validate_spec(spec)
    except ValueError as exc:
        safe_label = spec.name.strip() if isinstance(spec.name, str) and spec.name.strip() else ""
        result_name = _result_name(safe_label or "<invalid>")
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.FAIL,
            message=f"Invalid tool configuration: {exc}",
            details={
                "tool": safe_label or None,
                "installed": False,
                "required": bool(spec.required),
                "executable_path": None,
                "version": None,
                "error": str(exc),
            },
        )

    which = _default_which if which_func is None else which_func
    exec_runner = _default_runner if runner is None else runner
    result_name = _result_name(spec.name)

    if spec.executable_path is not None:
        resolved_path, path_error = _validate_configured_executable(spec.executable_path)
        if path_error is not None:
            return DiagnosticResult(
                name=result_name,
                status=CheckStatus.FAIL,
                message=f"Tool '{spec.name}' has an invalid configured path: {path_error}",
                details={
                    "tool": spec.name,
                    "command": spec.command,
                    "installed": False,
                    "required": spec.required,
                    "executable_path": spec.executable_path,
                    "version": None,
                    "error": path_error,
                },
            )
        executable = resolved_path
    else:
        try:
            executable = which(spec.command)
        except OSError as exc:
            return DiagnosticResult(
                name=result_name,
                status=CheckStatus.FAIL,
                message=f"Failed to locate tool '{spec.name}': {exc}",
                details={
                    "tool": spec.name,
                    "command": spec.command,
                    "installed": False,
                    "required": spec.required,
                    "executable_path": None,
                    "version": None,
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )

    if executable is None:
        status = CheckStatus.FAIL if spec.required else CheckStatus.WARNING
        label = "Required" if spec.required else "Optional"
        return DiagnosticResult(
            name=result_name,
            status=status,
            message=(
                f"{label} tool '{spec.name}' ('{spec.command}') is not installed or not on PATH."
            ),
            details={
                "tool": spec.name,
                "command": spec.command,
                "installed": False,
                "required": spec.required,
                "executable_path": None,
                "version": None,
            },
        )

    version, version_error = _run_version_probe(executable, spec, exec_runner)
    details: dict[str, Any] = {
        "tool": spec.name,
        "command": spec.command,
        "installed": True,
        "required": spec.required,
        "executable_path": executable,
        "version": version,
    }

    if version_error is not None:
        details["version_error"] = version_error
        return DiagnosticResult(
            name=result_name,
            status=CheckStatus.WARNING,
            message=(
                f"Tool '{spec.name}' found at '{executable}', "
                f"but version check failed: {version_error}"
            ),
            details=details,
        )

    if version is not None:
        message = f"Tool '{spec.name}' is installed ({version}) at '{executable}'."
    else:
        message = f"Tool '{spec.name}' is installed at '{executable}'."

    return DiagnosticResult(
        name=result_name,
        status=CheckStatus.PASS,
        message=message,
        details=details,
    )


def check_tools(
    specs: Sequence[ToolSpec] = DEFAULT_TOOLS,
    *,
    which_func: WhichFunc | None = None,
    runner: SubprocessRunner | None = None,
) -> list[DiagnosticResult]:
    """Detect all configured developer tools in deterministic order."""
    results = [check_tool(spec, which_func=which_func, runner=runner) for spec in specs]
    return sorted(results, key=lambda item: item.name.lower())
