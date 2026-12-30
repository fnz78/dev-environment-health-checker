"""Unit tests for :mod:`devcheck.reporter`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from devcheck.exceptions import ReportWriteError
from devcheck.models import CheckStatus, DiagnosticReport, DiagnosticResult
from devcheck.reporter import (
    REDACTED_PLACEHOLDER,
    determine_overall_status,
    render_json_report,
    render_terminal_report,
    write_json_report,
)

pytestmark = pytest.mark.unit


class TestTerminalAndJsonReports:
    """Tests covering healthy, warning, failed, and empty reports."""

    def test_healthy_report(self) -> None:
        report = DiagnosticReport.from_results(
            [
                DiagnosticResult(
                    name="python_version",
                    status=CheckStatus.PASS,
                    message="Python 3.12.0 meets 3.11.0.",
                ),
                DiagnosticResult(
                    name="tool:git",
                    status=CheckStatus.PASS,
                    message="git 2.47.0 detected.",
                ),
            ]
        )

        assert determine_overall_status(report) is CheckStatus.PASS

        terminal = render_terminal_report(report)
        assert "[PASS]" in terminal
        assert "python_version: Python 3.12.0 meets 3.11.0." in terminal
        assert "tool:git: git 2.47.0 detected." in terminal
        assert "Total: 2 | Passed: 2 | Warnings: 0 | Failed: 0" in terminal
        assert "Overall Status: PASS" in terminal

        parsed = json.loads(render_json_report(report))
        assert parsed["overall_status"] == "pass"
        assert parsed["summary"] == {"total": 2, "passed": 2, "warnings": 0, "failed": 0}
        assert len(parsed["results"]) == 2

    def test_warning_report(self) -> None:
        report = DiagnosticReport.from_results(
            [
                DiagnosticResult(name="python_version", status=CheckStatus.PASS, message="OK"),
                DiagnosticResult(
                    name="tool:docker",
                    status=CheckStatus.WARNING,
                    message="Optional tool missing.",
                ),
            ]
        )

        assert determine_overall_status(report) is CheckStatus.WARNING
        terminal = render_terminal_report(report)
        assert "[WARNING]" in terminal
        assert "Overall Status: WARNING" in terminal
        assert "Warnings: 1" in terminal

        parsed = json.loads(render_json_report(report))
        assert parsed["overall_status"] == "warning"
        assert parsed["summary"]["warnings"] == 1

    def test_failed_report_takes_precedence_over_warning(self) -> None:
        report = DiagnosticReport.from_results(
            [
                DiagnosticResult(name="tool:docker", status=CheckStatus.WARNING, message="Missing"),
                DiagnosticResult(name="env:API_KEY", status=CheckStatus.FAIL, message="Not set"),
                DiagnosticResult(name="python_version", status=CheckStatus.PASS, message="OK"),
            ]
        )

        assert determine_overall_status(report) is CheckStatus.FAIL
        terminal = render_terminal_report(report)
        assert "[FAIL]" in terminal
        assert "Overall Status: FAIL" in terminal
        assert "Total: 3 | Passed: 1 | Warnings: 1 | Failed: 1" in terminal

        parsed = json.loads(render_json_report(report))
        assert parsed["overall_status"] == "fail"
        assert parsed["summary"] == {"total": 3, "passed": 1, "warnings": 1, "failed": 1}

    def test_empty_report(self) -> None:
        report = DiagnosticReport.from_results([])

        assert determine_overall_status(report) is CheckStatus.PASS
        terminal = render_terminal_report(report)
        assert "No diagnostic checks were executed." in terminal
        assert "Total: 0 | Passed: 0 | Warnings: 0 | Failed: 0" in terminal
        assert "Overall Status: PASS" in terminal

        parsed = json.loads(render_json_report(report))
        assert parsed == {
            "overall_status": "pass",
            "results": [],
            "summary": {"total": 0, "passed": 0, "warnings": 0, "failed": 0},
        }


class TestDeterminismAndJsonValidity:
    """Tests for deterministic ordering, formatting, and JSON validity."""

    def test_deterministic_output_regardless_of_input_order(self) -> None:
        alpha = DiagnosticResult(name="alpha", status=CheckStatus.PASS, message="a ok")
        zeta = DiagnosticResult(
            name="zeta",
            status=CheckStatus.WARNING,
            message="z warn",
            details={"b": 2, "a": 1},
        )
        middle = DiagnosticResult(name="middle", status=CheckStatus.FAIL, message="m fail")

        report_one = DiagnosticReport.from_results([zeta, middle, alpha])
        report_two = DiagnosticReport.from_results([alpha, zeta, middle])

        assert render_terminal_report(report_one) == render_terminal_report(report_two)
        assert render_json_report(report_one) == render_json_report(report_two)

        json_text = render_json_report(report_one, indent=2)
        assert json_text.endswith("\n")
        assert "\n  " in json_text
        parsed = json.loads(json_text)
        assert [item["name"] for item in parsed["results"]] == ["alpha", "middle", "zeta"]

    def test_invalid_indent_raises_value_error(self) -> None:
        report = DiagnosticReport.from_results([])
        with pytest.raises(ValueError, match="indent"):
            render_json_report(report, indent=-1)

    def test_invalid_report_type_raises_type_error(self) -> None:
        with pytest.raises(TypeError, match="DiagnosticReport"):
            render_terminal_report("not-a-report")  # type: ignore[arg-type]


class TestSensitiveInformationRedaction:
    """Tests verifying defense-in-depth redaction in rendered reports."""

    def test_sensitive_values_are_redacted_in_json_and_terminal(self) -> None:
        secrets = [
            "sk-live-secret-9999",
            "super-db-password-42",
            "raw-env-value-777",
            "inline-token-abc",
        ]
        report = DiagnosticReport.from_results(
            [
                DiagnosticResult(
                    name="env:API_KEY",
                    status=CheckStatus.PASS,
                    message="Loaded API_KEY with token=inline-token-abc",
                    details={
                        "variable": "API_KEY",
                        "redacted": True,
                        "value": secrets[2],
                        "nested": {
                            "api_key": secrets[0],
                            "db_password": secrets[1],
                        },
                    },
                ),
            ]
        )

        terminal_output = render_terminal_report(report)
        json_output = render_json_report(report)

        for secret in secrets:
            assert secret not in terminal_output
            assert secret not in json_output

        assert REDACTED_PLACEHOLDER in terminal_output
        parsed = json.loads(json_output)
        details = parsed["results"][0]["details"]
        assert details["variable"] == "API_KEY"
        assert details["redacted"] is True
        assert details["value"] == REDACTED_PLACEHOLDER
        assert details["nested"]["api_key"] == REDACTED_PLACEHOLDER
        assert details["nested"]["db_password"] == REDACTED_PLACEHOLDER


class TestWriteJsonReport:
    """Tests for writing JSON reports to disk and handling filesystem errors."""

    def test_write_json_report_creates_valid_file(self, tmp_path: Path) -> None:
        report = DiagnosticReport.from_results(
            [DiagnosticResult(name="python_version", status=CheckStatus.PASS, message="ok")]
        )
        out_file = tmp_path / "report.json"

        written = write_json_report(report, out_file)

        assert written == out_file
        assert json.loads(out_file.read_text(encoding="utf-8")) == json.loads(
            render_json_report(report)
        )

    def test_write_json_report_to_directory_raises_error(self, tmp_path: Path) -> None:
        report = DiagnosticReport.from_results([])
        with pytest.raises(ReportWriteError, match="directory"):
            write_json_report(report, tmp_path)

    def test_write_json_report_missing_parent_raises_error(self, tmp_path: Path) -> None:
        report = DiagnosticReport.from_results([])
        target = tmp_path / "nonexistent-dir" / "report.json"
        with pytest.raises(ReportWriteError, match="Parent directory does not exist"):
            write_json_report(report, target)

    def test_write_json_report_permission_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report = DiagnosticReport.from_results([])
        target = tmp_path / "locked.json"

        def denied_write(*_args: Any, **_kwargs: Any) -> int:
            raise PermissionError("access denied")

        monkeypatch.setattr(Path, "write_text", denied_write)

        with pytest.raises(ReportWriteError, match="Permission denied"):
            write_json_report(report, target)

    @pytest.mark.parametrize("bad_path", ["", "   ", "bad\x00.json", 123])
    def test_write_json_report_invalid_path_raises_error(self, bad_path: Any) -> None:
        report = DiagnosticReport.from_results([])
        with pytest.raises(ReportWriteError, match="Output path"):
            write_json_report(report, bad_path)

    def test_write_json_report_uses_lf_line_endings_and_unicode_spaces_path(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / "my reports" / "café_出力"
        folder.mkdir(parents=True)
        target = folder / "health report.json"
        report = DiagnosticReport.from_results(
            [DiagnosticResult(name="python_version", status=CheckStatus.PASS, message="ok")]
        )

        write_json_report(report, target)

        raw = target.read_bytes()
        assert b"\r\n" not in raw
        assert raw.endswith(b"\n")
        assert json.loads(raw.decode("utf-8"))["overall_status"] == "pass"

    def test_write_json_report_generic_os_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report = DiagnosticReport.from_results([])
        target = tmp_path / "full.json"

        def full_disk(*_args: Any, **_kwargs: Any) -> int:
            raise OSError("No space left on device")

        monkeypatch.setattr(Path, "write_text", full_disk)

        with pytest.raises(ReportWriteError, match="Failed to write report"):
            write_json_report(report, target)
