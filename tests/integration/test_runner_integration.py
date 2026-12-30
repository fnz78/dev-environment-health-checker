"""Integration tests for :mod:`devcheck.runner`."""

from __future__ import annotations

import os
import subprocess
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest

from devcheck.config import load_config, parse_config_mapping
from devcheck.exceptions import (
    ConfigFileNotFoundError,
    ConfigParseError,
    ConfigValidationError,
)
from devcheck.models import CheckStatus, DiagnosticReport, ReportSummary
from devcheck.runner import CheckDependencies, run_diagnostics

pytestmark = pytest.mark.integration

Usage = namedtuple("Usage", ["total", "used", "free"])
GIB = 1024**3


def _write_toml(tmp_path: Path, content: str, name: str = "devcheck.toml") -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def _ok_runner(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    versions = {
        "/usr/bin/git": "git version 2.47.0\n",
        "/usr/bin/docker": "Docker version 27.3.1\n",
        "/usr/bin/node": "v22.5.0\n",
    }
    return subprocess.CompletedProcess(
        args=args,
        returncode=0,
        stdout=versions.get(args[0], "1.0.0\n"),
        stderr="",
    )


def _full_config_toml(target_cfg: Path, fake_exe: Path) -> str:
    return f"""
[python]
min_version = "3.11.0"
max_version = "3.14.99"

[disk]
[[disk.paths]]
path = "/workspace"
min_free_gb = 5.0

[[disk.paths]]
path = "/cache"
min_free_gb = 2.0

[env]
required = ["API_TOKEN", "PATH"]
optional = ["OPTIONAL_FLAG"]

[[tools]]
name = "node"
command = "node"
required = false

[[tools]]
name = "git"
command = "git"
required = true

[[tools]]
name = "docker"
command = "docker"
required = true

[config_files]
[[config_files.files]]
path = {target_cfg.as_posix()!r}
format = "toml"
required = true

[executables]
[[executables.paths]]
name = "helper"
path = {fake_exe.as_posix()!r}
required = true
"""


class TestRunnerIntegration:
    """End-to-end tests combining config loading, checks, and DiagnosticReport."""

    def test_all_checks_passing_and_deterministic(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        target_cfg = _write_toml(tmp_path, '[tool]\nname = "demo"\n', name="app.toml")
        fake_exe = tmp_path / "helper"
        fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _mode: True)

        cfg_path = _write_toml(tmp_path, _full_config_toml(target_cfg, fake_exe))
        config = load_config(cfg_path)

        secret_value = "super-secret-token-xyz-123"
        deps = CheckDependencies(
            version_provider=lambda: (3, 12, 4),
            disk_usage_provider=lambda _p: Usage(total=100 * GIB, used=40 * GIB, free=60 * GIB),
            env={
                "API_TOKEN": secret_value,
                "PATH": "/usr/bin",
                "OPTIONAL_FLAG": "enabled",
            },
            which_func=lambda cmd: f"/usr/bin/{cmd}",
            command_runner=_ok_runner,
        )

        report_a = run_diagnostics(config, dependencies=deps)
        report_b = run_diagnostics(config, dependencies=deps)

        assert isinstance(report_a, DiagnosticReport)
        assert report_a == report_b
        assert report_a.to_json() == report_b.to_json()
        assert report_a.summary == ReportSummary(total=11, passed=11, warnings=0, failed=0)
        assert [r.name for r in report_a.results] == [
            "python_version",
            "disk_space:/cache",
            "disk_space:/workspace",
            "env:API_TOKEN",
            "env:OPTIONAL_FLAG",
            "env:PATH",
            "tool:docker",
            "tool:git",
            "tool:node",
            f"config_file:{target_cfg.as_posix()}",
            "executable:helper",
        ]
        # No secret leakage and no direct terminal printing.
        assert secret_value not in report_a.to_json()
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""

    def test_one_missing_dependency_continues_all_other_checks(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        target_cfg = _write_toml(tmp_path, '[tool]\nname = "demo"\n', name="app.toml")
        fake_exe = tmp_path / "helper"
        fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _mode: True)

        cfg_path = _write_toml(tmp_path, _full_config_toml(target_cfg, fake_exe))
        config = load_config(cfg_path)

        deps = CheckDependencies(
            version_provider=lambda: (3, 12, 4),
            disk_usage_provider=lambda _p: Usage(total=100 * GIB, used=20 * GIB, free=80 * GIB),
            env={"API_TOKEN": "present", "PATH": "/usr/bin", "OPTIONAL_FLAG": "1"},
            which_func=lambda cmd: None if cmd == "docker" else f"/usr/bin/{cmd}",
            command_runner=_ok_runner,
        )

        report = run_diagnostics(config, dependencies=deps)

        assert report.summary == ReportSummary(total=11, passed=10, warnings=0, failed=1)
        by_name = {r.name: r for r in report.results}
        assert by_name["tool:docker"].status is CheckStatus.FAIL
        assert by_name["tool:git"].status is CheckStatus.PASS
        assert by_name["tool:node"].status is CheckStatus.PASS

    def test_multiple_failed_checks_all_reported(self, tmp_path: Path) -> None:
        broken_toml = _write_toml(tmp_path, "[broken\n", name="broken.toml")
        missing_exe = tmp_path / "missing-exe"

        config = load_config(_write_toml(tmp_path, _full_config_toml(broken_toml, missing_exe)))
        deps = CheckDependencies(
            version_provider=lambda: (3, 10, 0),
            disk_usage_provider=lambda _p: Usage(total=10 * GIB, used=9 * GIB, free=1 * GIB),
            env={"PATH": "/usr/bin"},  # API_TOKEN missing, OPTIONAL_FLAG missing
            which_func=lambda _cmd: None,  # git & docker fail, node warns
            command_runner=_ok_runner,
        )

        report = run_diagnostics(config, dependencies=deps)

        assert report.summary.total == 11
        # Passed: env:PATH (1)
        # Warnings: env:OPTIONAL_FLAG, tool:node (2)
        # Failed: python, 2 disk, env:API_TOKEN, tool:docker, tool:git, config_file, executable (8)
        assert report.summary == ReportSummary(total=11, passed=1, warnings=2, failed=8)

    def test_python_max_version_exceeded_fails(self) -> None:
        config = parse_config_mapping(
            {
                "python": {"min_version": "3.11.0", "max_version": "3.13.99"},
                "tools": [],
            }
        )
        deps = CheckDependencies(version_provider=lambda: (3, 14, 0))

        report = run_diagnostics(config, dependencies=deps)

        assert report.summary == ReportSummary(total=1, passed=0, warnings=0, failed=1)
        assert report.results[0].name == "python_version"
        assert "exceeds maximum" in report.results[0].message

    def test_configuration_errors(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigFileNotFoundError):
            load_config(tmp_path / "absent.toml")

        bad_toml = _write_toml(tmp_path, "[python\nmin_version = '3.11'\n")
        with pytest.raises(ConfigParseError):
            load_config(bad_toml)

        with pytest.raises(ConfigValidationError):
            run_diagnostics({"python": {"min_version": "3.11.0"}})  # type: ignore[arg-type]

    def test_unexpected_diagnostic_failure_is_isolated(self) -> None:
        config = parse_config_mapping(
            {
                "python": {"min_version": "3.11.0"},
                "disk": {"paths": [{"path": "/boom", "min_free_gb": 1.0}]},
                "env": {"required": ["SECRET_VAR"]},
                "tools": [{"name": "git", "command": "git", "required": True}],
            }
        )

        class ExplodingEnv:
            def __contains__(self, _key: object) -> bool:
                raise RuntimeError("leaky-secret-token-should-be-redacted")

            def __getitem__(self, _key: str) -> str:
                raise RuntimeError("leaky-secret-token-should-be-redacted")

        def exploding_check() -> Any:
            raise RuntimeError("unexpected boom")

        def wrong_type_check() -> Any:
            return "not a DiagnosticResult"

        deps = CheckDependencies(
            version_provider=lambda: (3, 12, 0),
            disk_usage_provider=lambda _p: Usage(total=10 * GIB, used=1 * GIB, free=9 * GIB),
            env=ExplodingEnv(),  # type: ignore[arg-type]
            which_func=lambda cmd: f"/usr/bin/{cmd}",
            command_runner=_ok_runner,
            extra_checks=(
                ("extra:boom", exploding_check),
                ("extra:bad_type", wrong_type_check),
            ),
        )

        report = run_diagnostics(config, dependencies=deps)

        assert report.summary == ReportSummary(total=6, passed=3, warnings=0, failed=3)
        by_name = {r.name: r for r in report.results}
        assert by_name["python_version"].status is CheckStatus.PASS
        assert by_name["disk_space:/boom"].status is CheckStatus.PASS
        assert by_name["tool:git"].status is CheckStatus.PASS
        assert by_name["extra:boom"].status is CheckStatus.FAIL
        assert by_name["extra:boom"].details is not None
        assert by_name["extra:boom"].details["unexpected"] is True
        assert by_name["extra:bad_type"].status is CheckStatus.FAIL
        assert "unexpected type" in by_name["extra:bad_type"].message
        # Exception text from env checks must be redacted!
        assert by_name["env:SECRET_VAR"].status is CheckStatus.FAIL
        assert "leaky-secret-token-should-be-redacted" not in report.to_json()
