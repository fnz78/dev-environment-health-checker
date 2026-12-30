"""Unit tests for :mod:`devcheck.checks.tools_check`."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from devcheck.checks.tools_check import (
    DEFAULT_TOOLS,
    ToolSpec,
    check_tool,
    check_tools,
)
from devcheck.models import CheckStatus

pytestmark = pytest.mark.unit


def _completed(
    args: list[str],
    *,
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=args,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


class TestToolDetection:
    """Tests for installed and missing developer tools."""

    def test_tool_installed_with_version(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            shutil,
            "which",
            lambda cmd: "/usr/bin/git" if cmd == "git" else None,
        )
        captured_calls: list[tuple[list[str], float]] = []

        def fake_runner(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
            captured_calls.append((args, timeout))
            return _completed(args, stdout="git version 2.47.0\n")

        spec = ToolSpec(name="git", command="git", required=True, timeout_seconds=3.0)
        result = check_tool(spec, runner=fake_runner)

        assert result.name == "tool:git"
        assert result.status is CheckStatus.PASS
        assert "2.47.0" in result.message
        assert result.details == {
            "tool": "git",
            "command": "git",
            "installed": True,
            "required": True,
            "executable_path": "/usr/bin/git",
            "version": "git version 2.47.0",
        }
        assert captured_calls == [(["/usr/bin/git", "--version"], 3.0)]

    def test_tool_missing_required_fails(self) -> None:
        spec = ToolSpec(name="docker", command="docker", required=True)
        result = check_tool(spec, which_func=lambda _cmd: None)

        assert result.status is CheckStatus.FAIL
        assert "not installed" in result.message
        assert result.details is not None
        assert result.details["installed"] is False
        assert result.details["executable_path"] is None

    def test_tool_missing_optional_warns(self) -> None:
        spec = ToolSpec(name="node", command="node", required=False)
        result = check_tool(spec, which_func=lambda _cmd: None)

        assert result.status is CheckStatus.WARNING
        assert "Optional" in result.message
        assert result.details is not None
        assert result.details["installed"] is False

    def test_version_extracted_from_stderr_when_stdout_empty(self) -> None:
        spec = ToolSpec(name="java", command="java", version_args=("-version",))
        result = check_tool(
            spec,
            which_func=lambda _cmd: "/usr/bin/java",
            runner=lambda args, *, timeout: _completed(
                args,
                stdout="",
                stderr='openjdk version "21.0.4"\nOpenJDK Runtime Environment\n',
            ),
        )

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["version"] == 'openjdk version "21.0.4"'

    def test_tool_without_version_args_skips_probe(self) -> None:
        def should_not_run(_args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
            raise AssertionError("runner should not be invoked when version_args is empty")

        spec = ToolSpec(name="custom", command="custom", version_args=())
        result = check_tool(
            spec,
            which_func=lambda _cmd: "/usr/local/bin/custom",
            runner=should_not_run,
        )

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["version"] is None

    def test_default_tools_adapt_to_any_machine(self) -> None:
        # Simulate a machine that only has git and node installed (no docker/npm).
        installed_map = {
            "git": "/usr/bin/git",
            "node": "/usr/local/bin/node",
        }
        versions = {
            "/usr/bin/git": "git version 2.45.0",
            "/usr/local/bin/node": "v22.5.1",
        }

        results = check_tools(
            DEFAULT_TOOLS,
            which_func=lambda cmd: installed_map.get(cmd),
            runner=lambda args, *, timeout: _completed(args, stdout=versions[args[0]]),
        )

        assert [r.name for r in results] == ["tool:docker", "tool:git", "tool:node", "tool:npm"]
        by_name = {r.name: r for r in results}
        assert by_name["tool:git"].status is CheckStatus.PASS
        assert by_name["tool:node"].status is CheckStatus.PASS
        assert by_name["tool:docker"].status is CheckStatus.WARNING
        assert by_name["tool:npm"].status is CheckStatus.WARNING


class TestConfiguredExecutablePath:
    """Tests for explicit executable_path validation."""

    def test_executable_exists_at_configured_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_bin = tmp_path / "custom-tool"
        fake_bin.write_text("#!/bin/sh\necho 1.0\n", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _mode: True)

        spec = ToolSpec(
            name="custom-tool",
            command="custom-tool",
            executable_path=str(fake_bin),
        )
        result = check_tool(
            spec,
            runner=lambda args, *, timeout: _completed(args, stdout="custom-tool 1.2.3\n"),
        )

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["executable_path"] == str(fake_bin)
        assert result.details["version"] == "custom-tool 1.2.3"

    def test_nonexistent_executable_path_fails(self, tmp_path: Path) -> None:
        missing = tmp_path / "does-not-exist"
        spec = ToolSpec(name="docker", command="docker", executable_path=str(missing))

        result = check_tool(spec)

        assert result.status is CheckStatus.FAIL
        assert "does not exist" in result.message
        assert result.details is not None
        assert result.details["installed"] is False

    def test_directory_executable_path_fails(self, tmp_path: Path) -> None:
        spec = ToolSpec(name="node", command="node", executable_path=str(tmp_path))

        result = check_tool(spec)

        assert result.status is CheckStatus.FAIL
        assert "not a file" in result.message

    def test_non_executable_file_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_bin = tmp_path / "not-exec"
        fake_bin.write_text("data", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _mode: False)

        spec = ToolSpec(name="npm", command="npm", executable_path=str(fake_bin))
        result = check_tool(spec)

        assert result.status is CheckStatus.FAIL
        assert "not executable" in result.message

    @pytest.mark.parametrize("bad_path", ["", "   ", "bad\x00exe"])
    def test_invalid_configured_path_string_fails(self, bad_path: str) -> None:
        spec = ToolSpec(name="git", command="git", executable_path=bad_path)
        result = check_tool(spec)
        assert result.status is CheckStatus.FAIL
        assert "invalid configured path" in result.message


class TestVersionProbeErrorsAndSafety:
    """Tests for version command failures, timeouts, and safe subprocess usage."""

    def test_version_command_nonzero_exit_warns(self) -> None:
        spec = ToolSpec(name="docker", command="docker")
        result = check_tool(
            spec,
            which_func=lambda _cmd: "/usr/bin/docker",
            runner=lambda args, *, timeout: _completed(
                args,
                returncode=1,
                stderr="Cannot connect to Docker daemon\n",
            ),
        )

        assert result.status is CheckStatus.WARNING
        assert result.details is not None
        assert result.details["installed"] is True
        assert result.details["version"] is None
        assert "exited with code 1" in result.details["version_error"]
        assert "Cannot connect to Docker daemon" in result.details["version_error"]

    def test_version_command_timeout_warns(self) -> None:
        def timeout_runner(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(cmd=args, timeout=timeout)

        spec = ToolSpec(name="docker", command="docker", timeout_seconds=2.5)
        result = check_tool(
            spec,
            which_func=lambda _cmd: "/usr/bin/docker",
            runner=timeout_runner,
        )

        assert result.status is CheckStatus.WARNING
        assert result.details is not None
        assert result.details["installed"] is True
        assert "timed out after 2.5s" in result.details["version_error"]

    def test_version_command_os_error_warns(self) -> None:
        def broken_runner(_args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
            raise OSError("Permission denied")

        spec = ToolSpec(name="node", command="node")
        result = check_tool(
            spec,
            which_func=lambda _cmd: "/usr/bin/node",
            runner=broken_runner,
        )

        assert result.status is CheckStatus.WARNING
        assert result.details is not None
        assert result.details["installed"] is True
        assert "OSError: Permission denied" in result.details["version_error"]

    def test_default_runner_disables_shell_and_passes_timeout(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, Any] = {}

        def fake_subprocess_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            captured["args"] = args
            captured["kwargs"] = kwargs
            return _completed(args, stdout="node v22.0.0\n")

        monkeypatch.setattr(subprocess, "run", fake_subprocess_run)

        spec = ToolSpec(name="node", command="node", timeout_seconds=4.0)
        result = check_tool(spec, which_func=lambda _cmd: "/usr/bin/node")

        assert result.status is CheckStatus.PASS
        assert captured["args"] == ["/usr/bin/node", "--version"]
        assert captured["kwargs"]["shell"] is False
        assert captured["kwargs"]["timeout"] == 4.0
        assert captured["kwargs"]["capture_output"] is True
        assert captured["kwargs"]["check"] is False

    def test_invalid_tool_spec_fails_gracefully(self) -> None:
        spec = ToolSpec(name="custom", command="custom", timeout_seconds=0)
        result = check_tool(spec)

        assert result.status is CheckStatus.FAIL
        assert "Invalid tool configuration" in result.message
        assert json.loads(result.to_json())["status"] == "fail"

    @pytest.mark.parametrize(
        "bad_spec",
        [
            ToolSpec(name="   ", command="git"),
            ToolSpec(name="git", command=""),
            ToolSpec(name="git", command="git\x00bad"),
            ToolSpec(name="git", command="git", version_args=("--version\x00",)),
        ],
    )
    def test_invalid_tool_spec_variants_fail_gracefully(self, bad_spec: ToolSpec) -> None:
        result = check_tool(bad_spec)
        assert result.status is CheckStatus.FAIL
        assert "Invalid tool configuration" in result.message

    def test_which_os_error_fails_gracefully(self) -> None:
        def broken_which(_cmd: str) -> str | None:
            raise OSError("PATH lookup failed")

        result = check_tool(ToolSpec(name="git", command="git"), which_func=broken_which)
        assert result.status is CheckStatus.FAIL
        assert "Failed to locate tool" in result.message

    def test_configured_executable_os_error_fails_gracefully(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        exe = tmp_path / "tool"
        exe.write_text("x", encoding="utf-8")

        def denied_exists(_self: Path) -> bool:
            raise OSError("drive offline")

        monkeypatch.setattr(Path, "exists", denied_exists)

        result = check_tool(ToolSpec(name="custom", command="custom", executable_path=str(exe)))
        assert result.status is CheckStatus.FAIL
        assert "Unable to access configured executable path" in result.message

    def test_extracts_first_non_empty_line_and_handles_blank_output(self) -> None:
        result = check_tool(
            ToolSpec(name="git", command="git"),
            which_func=lambda _cmd: "/usr/bin/git",
            runner=lambda args, *, timeout: _completed(args, stdout="\n  \ngit version 2.50.0\n"),
        )
        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["version"] == "git version 2.50.0"

        blank_result = check_tool(
            ToolSpec(name="tool", command="tool"),
            which_func=lambda _cmd: "/usr/bin/tool",
            runner=lambda args, *, timeout: _completed(args, stdout="   \n", stderr=""),
        )
        assert blank_result.status is CheckStatus.PASS
        assert blank_result.details is not None
        assert blank_result.details["version"] is None
