"""Unit tests for :mod:`devcheck.models`."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from devcheck.models import CheckStatus, DiagnosticResult, ReportSummary

pytestmark = pytest.mark.unit


class TestDiagnosticResultCreation:
    """Tests covering valid DiagnosticResult instantiation."""

    def test_create_pass_result(self) -> None:
        result = DiagnosticResult(
            name="python_version",
            status=CheckStatus.PASS,
            message="Python 3.14.0 meets >=3.11.0.",
            details={"detected": "3.14.0", "min_version": "3.11.0"},
        )

        assert result.name == "python_version"
        assert result.status is CheckStatus.PASS
        assert result.status.value == "pass"
        assert result.message == "Python 3.14.0 meets >=3.11.0."
        assert result.details == {"detected": "3.14.0", "min_version": "3.11.0"}

    def test_create_warning_result(self) -> None:
        result = DiagnosticResult(
            name="disk_space",
            status=CheckStatus.WARNING,
            message="Free disk space is close to threshold.",
            details={"free_gb": 2.4, "min_free_gb": 2.0},
        )

        assert result.status is CheckStatus.WARNING
        assert result.status.value == "warning"
        assert result.details == {"free_gb": 2.4, "min_free_gb": 2.0}

    def test_create_fail_result_without_details(self) -> None:
        result = DiagnosticResult(
            name="tool_docker",
            status=CheckStatus.FAIL,
            message="docker executable was not found on PATH.",
        )

        assert result.status is CheckStatus.FAIL
        assert result.status.value == "fail"
        assert result.details is None

    @pytest.mark.parametrize(
        ("raw_status", "expected"),
        [
            ("pass", CheckStatus.PASS),
            ("warning", CheckStatus.WARNING),
            ("fail", CheckStatus.FAIL),
        ],
    )
    def test_accepts_valid_status_strings(self, raw_status: str, expected: CheckStatus) -> None:
        result = DiagnosticResult(name="check", status=raw_status, message="ok")  # type: ignore[arg-type]
        assert result.status is expected

    def test_details_are_defensively_copied(self) -> None:
        source: dict[str, Any] = {"nested": {"flag": True}}
        result = DiagnosticResult(
            name="env_var",
            status=CheckStatus.PASS,
            message="Variable is set.",
            details=source,
        )

        source["nested"]["flag"] = False
        assert result.details == {"nested": {"flag": True}}

        exported = result.to_dict()
        exported["details"]["nested"]["flag"] = False
        assert result.details == {"nested": {"flag": True}}

    def test_result_is_immutable(self) -> None:
        result = DiagnosticResult(
            name="git",
            status=CheckStatus.PASS,
            message="git detected.",
        )

        with pytest.raises(FrozenInstanceError):
            result.status = CheckStatus.FAIL  # type: ignore[misc]


class TestDiagnosticResultValidation:
    """Tests covering invalid inputs and status validation."""

    @pytest.mark.parametrize(
        "bad_status",
        [
            "invalid",
            "warn",
            "PASS",
            "error",
            "",
            None,
            123,
        ],
    )
    def test_invalid_status_raises_value_error(self, bad_status: Any) -> None:
        with pytest.raises(ValueError, match="Invalid status"):
            DiagnosticResult(name="check", status=bad_status, message="msg")

    @pytest.mark.parametrize("bad_name", ["", "   ", 42])
    def test_invalid_name_raises_value_error(self, bad_name: Any) -> None:
        with pytest.raises(ValueError, match="name must be a non-empty string"):
            DiagnosticResult(name=bad_name, status=CheckStatus.PASS, message="msg")

    def test_non_string_message_raises_type_error(self) -> None:
        with pytest.raises(TypeError, match="message must be a string"):
            DiagnosticResult(name="check", status=CheckStatus.PASS, message=123)  # type: ignore[arg-type]

    def test_non_mapping_details_raises_type_error(self) -> None:
        with pytest.raises(TypeError, match="details must be a mapping or None"):
            DiagnosticResult(
                name="check",
                status=CheckStatus.PASS,
                message="msg",
                details=["not", "a", "mapping"],  # type: ignore[arg-type]
            )


class TestJsonSerialization:
    """Tests covering stable field names and deterministic JSON serialization."""

    def test_result_to_dict_has_stable_fields(self) -> None:
        result = DiagnosticResult(
            name="python_version",
            status=CheckStatus.PASS,
            message="OK",
        )

        assert result.to_dict() == {
            "name": "python_version",
            "status": "pass",
            "message": "OK",
            "details": None,
        }

    def test_result_json_is_deterministic_across_dict_key_orders(self) -> None:
        result_a = DiagnosticResult(
            name="disk_space",
            status=CheckStatus.WARNING,
            message="Low disk space.",
            details={"zeta": 1, "alpha": {"b": 2, "a": 3}},
        )
        result_b = DiagnosticResult(
            name="disk_space",
            status=CheckStatus.WARNING,
            message="Low disk space.",
            details={"alpha": {"a": 3, "b": 2}, "zeta": 1},
        )

        json_a = result_a.to_json()
        json_b = result_b.to_json()

        assert json_a == json_b
        assert json_a == (
            '{"details": {"alpha": {"a": 3, "b": 2}, "zeta": 1}, '
            '"message": "Low disk space.", '
            '"name": "disk_space", '
            '"status": "warning"}'
        )
        assert json.loads(json_a) == result_a.to_dict()

    def test_result_json_pretty_indent(self) -> None:
        result = DiagnosticResult(name="git", status=CheckStatus.PASS, message="OK")
        rendered = result.to_json(indent=2)
        assert "\n" in rendered
        assert json.loads(rendered) == result.to_dict()

    def test_summary_json_serialization(self) -> None:
        summary = ReportSummary(total=4, passed=2, warnings=1, failed=1)
        serialized = summary.to_json()

        assert serialized == '{"failed": 1, "passed": 2, "total": 4, "warnings": 1}'
        assert json.loads(serialized) == {
            "total": 4,
            "passed": 2,
            "warnings": 1,
            "failed": 1,
        }


class TestReportSummary:
    """Tests covering ReportSummary computation and invariants."""

    def test_from_results_counts_all_statuses(self) -> None:
        results = [
            DiagnosticResult(name="python", status=CheckStatus.PASS, message="ok"),
            DiagnosticResult(name="git", status=CheckStatus.PASS, message="ok"),
            DiagnosticResult(name="docker", status=CheckStatus.WARNING, message="warn"),
            DiagnosticResult(name="env_api_key", status=CheckStatus.FAIL, message="missing"),
        ]

        summary = ReportSummary.from_results(results)

        assert summary.total == 4
        assert summary.passed == 2
        assert summary.warnings == 1
        assert summary.failed == 1

    def test_from_empty_results(self) -> None:
        summary = ReportSummary.from_results([])
        assert summary == ReportSummary(total=0, passed=0, warnings=0, failed=0)

    def test_mismatched_total_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="total"):
            ReportSummary(total=5, passed=1, warnings=1, failed=1)

    @pytest.mark.parametrize("bad_count", [-1, True, 1.5])
    def test_invalid_count_raises_value_error(self, bad_count: Any) -> None:
        with pytest.raises(ValueError, match="non-negative integer"):
            ReportSummary(total=0, passed=bad_count, warnings=0, failed=0)


class TestDiagnosticReportValidation:
    """Tests covering DiagnosticReport construction invariants."""

    def test_non_result_element_raises_type_error(self) -> None:
        from devcheck.models import DiagnosticReport

        with pytest.raises(TypeError, match="DiagnosticResult"):
            DiagnosticReport(
                results=("bad",),  # type: ignore[arg-type]
                summary=ReportSummary(total=1, passed=1, warnings=0, failed=0),
            )

    def test_mismatched_summary_raises_value_error(self) -> None:
        from devcheck.models import DiagnosticReport

        result = DiagnosticResult(name="python", status=CheckStatus.PASS, message="ok")
        with pytest.raises(ValueError, match="does not match"):
            DiagnosticReport(
                results=(result,),
                summary=ReportSummary(total=1, passed=0, warnings=1, failed=0),
            )
