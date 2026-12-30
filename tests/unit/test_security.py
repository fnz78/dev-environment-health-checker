"""Security and privacy audit tests for the ``devcheck`` package."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from devcheck.checks.environment_check import check_environment_variables
from devcheck.checks.tools_check import ToolSpec, check_tool
from devcheck.models import CheckStatus, DiagnosticReport, DiagnosticResult
from devcheck.reporter import REDACTED_PLACEHOLDER, render_json_report, render_terminal_report

pytestmark = pytest.mark.unit

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "devcheck"
FORBIDDEN_NETWORK_AND_PII_IMPORTS = {
    "urllib",
    "http",
    "socket",
    "requests",
    "httpx",
    "ftplib",
    "smtplib",
    "getpass",
}


class TestStaticSecurityAudit:
    """AST-based checks enforcing privacy, no networking, and safe subprocess usage."""

    def test_no_network_or_user_identity_imports(self) -> None:
        violations: list[str] = []
        for py_file in sorted(SRC_ROOT.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        if top in FORBIDDEN_NETWORK_AND_PII_IMPORTS:
                            violations.append(f"{py_file.name}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    if top in FORBIDDEN_NETWORK_AND_PII_IMPORTS:
                        violations.append(f"{py_file.name}: from {node.module} import ...")

        assert violations == []

    def test_no_shell_true_anywhere_in_package(self) -> None:
        violations: list[str] = []
        for py_file in sorted(SRC_ROOT.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if (
                            kw.arg == "shell"
                            and isinstance(kw.value, ast.Constant)
                            and kw.value.value is True
                        ):
                            violations.append(f"{py_file.name}:{node.lineno}")

        assert violations == []

    def test_no_print_calls_outside_cli(self) -> None:
        violations: list[str] = []
        for py_file in sorted(SRC_ROOT.rglob("*.py")):
            if py_file.name == "cli.py":
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "print"
                ):
                    violations.append(f"{py_file.name}:{node.lineno}")

        assert violations == []


class TestRuntimeSecurityGuarantees:
    """Behavioral tests verifying injection safety, timeouts, and secret redaction."""

    def test_shell_injection_payload_is_never_executed_via_shell(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mock_run = MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[], returncode=0, stdout="1.0.0\n", stderr=""
            )
        )
        monkeypatch.setattr(subprocess, "run", mock_run)

        payload_cmd = "git; echo PWNED && whoami"
        spec = ToolSpec(
            name="evil",
            command=payload_cmd,
            version_args=("--version", "$(id)"),
            timeout_seconds=2.0,
        )
        check_tool(spec, which_func=lambda cmd: f"/fake/{cmd}")

        mock_run.assert_called_once()
        called_args = mock_run.call_args.args[0]
        called_kwargs: dict[str, Any] = mock_run.call_args.kwargs
        assert called_args == [f"/fake/{payload_cmd}", "--version", "$(id)"]
        assert called_kwargs["shell"] is False
        assert called_kwargs["timeout"] == 2.0
        assert called_kwargs["encoding"] == "utf-8"
        assert called_kwargs["errors"] == "replace"

    def test_never_dumps_unconfigured_environment_secrets(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("UNRELATED_AWS_SECRET", "aws-secret-never-dump-12345")
        monkeypatch.setenv("CONFIGURED_TOKEN", "configured-secret-never-leak-67890")

        results = check_environment_variables(required=["CONFIGURED_TOKEN"])
        report = DiagnosticReport.from_results(results)

        combined = render_terminal_report(report) + render_json_report(report)
        assert "UNRELATED_AWS_SECRET" not in combined
        assert "aws-secret-never-dump-12345" not in combined
        assert "configured-secret-never-leak-67890" not in combined

    def test_reporter_redacts_secrets_nested_in_lists_and_tuples(self) -> None:
        report = DiagnosticReport.from_results(
            [
                DiagnosticResult(
                    name="env:MULTI",
                    status=CheckStatus.PASS,
                    message="Checked credentials",
                    details={
                        "items": [{"token": "list-secret-111"}],
                        "pair": ({"password": "tuple-secret-222"}, "safe-text"),
                    },
                )
            ]
        )

        json_text = render_json_report(report)
        assert "list-secret-111" not in json_text
        assert "tuple-secret-222" not in json_text
        assert json_text.count(REDACTED_PLACEHOLDER) == 2
