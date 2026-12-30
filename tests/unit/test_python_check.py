"""Unit tests for :mod:`devcheck.checks.python_check`."""

from __future__ import annotations

import json
import sys
from typing import Any

import pytest

from devcheck.checks.python_check import (
    CHECK_NAME,
    check_python_version,
    parse_version,
)
from devcheck.models import CheckStatus

pytestmark = pytest.mark.unit


class TestSupportedVersions:
    """Tests for supported Python versions."""

    def test_supported_version_via_provider(self) -> None:
        result = check_python_version(
            min_version="3.11.0",
            version_provider=lambda: (3, 12, 4, "final", 0),
        )

        assert result.name == CHECK_NAME
        assert result.status is CheckStatus.PASS
        assert "3.12.4" in result.message
        assert "3.11.0" in result.message
        assert result.details == {
            "detected_version": "3.12.4",
            "min_version": "3.11.0",
            "supported": True,
        }

    def test_supported_version_via_monkeypatch_sys_version_info(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sys, "version_info", (3, 13, 1, "final", 0))

        result = check_python_version(min_version="3.11")

        assert result.status is CheckStatus.PASS
        assert result.details == {
            "detected_version": "3.13.1",
            "min_version": "3.11.0",
            "supported": True,
        }

    def test_no_direct_terminal_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        check_python_version(
            min_version="3.11.0",
            version_provider=lambda: (3, 12, 0),
        )
        check_python_version(
            min_version="3.11.0",
            version_provider=lambda: (3, 9, 0),
        )

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestUnsupportedVersions:
    """Tests for unsupported Python versions."""

    def test_older_minor_version_fails_gracefully(self) -> None:
        result = check_python_version(
            min_version="3.11.0",
            version_provider=lambda: (3, 10, 14, "final", 0),
        )

        assert result.name == CHECK_NAME
        assert result.status is CheckStatus.FAIL
        assert "3.10.14" in result.message
        assert "3.11.0" in result.message
        assert result.details == {
            "detected_version": "3.10.14",
            "min_version": "3.11.0",
            "supported": False,
        }

    def test_older_major_version_fails_gracefully(self) -> None:
        result = check_python_version(
            min_version="3.11.0",
            version_provider=lambda: (2, 7, 18),
        )

        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert result.details["detected_version"] == "2.7.18"
        assert result.details["supported"] is False


class TestVersionComparisonBoundaries:
    """Boundary tests for major, minor, and micro version comparisons."""

    @pytest.mark.parametrize(
        ("detected", "min_version", "expected_status", "expected_detected"),
        [
            ((3, 11, 0), "3.11.0", CheckStatus.PASS, "3.11.0"),
            ((3, 11, 0), "3.11", CheckStatus.PASS, "3.11.0"),
            ((3, 11), (3, 11, 0), CheckStatus.PASS, "3.11.0"),
            ((3, 10, 99), "3.11.0", CheckStatus.FAIL, "3.10.99"),
            ((3, 11, 0), "3.11.1", CheckStatus.FAIL, "3.11.0"),
            ((3, 11, 1), "3.11.1", CheckStatus.PASS, "3.11.1"),
            ((3, 11, 2), "3.11.1", CheckStatus.PASS, "3.11.2"),
            ((3, 12, 0), "3.11.99", CheckStatus.PASS, "3.12.0"),
            ("3.11.0", "3.11.0", CheckStatus.PASS, "3.11.0"),
            ("3.10.15", "3.11.0", CheckStatus.FAIL, "3.10.15"),
            ((4, 0, 0), "3.99.99", CheckStatus.PASS, "4.0.0"),
        ],
    )
    def test_boundary_comparison(
        self,
        detected: Any,
        min_version: Any,
        expected_status: CheckStatus,
        expected_detected: str,
    ) -> None:
        result = check_python_version(
            min_version=min_version,
            version_provider=lambda: detected,
        )

        assert result.status is expected_status
        assert result.details is not None
        assert result.details["detected_version"] == expected_detected
        assert result.details["supported"] is (expected_status is CheckStatus.PASS)


class TestUnexpectedVersionInputs:
    """Tests for malformed, invalid, or failing version inputs."""

    @pytest.mark.parametrize(
        "bad_detected",
        [
            "not-a-version",
            "",
            "3",
            "3.11.x",
            "3.11.0.1",
            "-3.11.0",
            (3,),
            ("3", "11", "0"),
            (True, 11, 0),
            (3, -1, 0),
            None,
            314,
            {"major": 3, "minor": 11},
        ],
    )
    def test_unexpected_detected_version_returns_fail_result(self, bad_detected: Any) -> None:
        result = check_python_version(
            min_version="3.11.0",
            version_provider=lambda: bad_detected,
        )

        assert result.name == CHECK_NAME
        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert result.details["supported"] is False
        assert result.details["min_version"] == "3.11.0"
        assert "error" in result.details
        # Must remain JSON-serializable even for arbitrary unexpected objects.
        assert json.loads(result.to_json())["status"] == "fail"

    @pytest.mark.parametrize(
        "bad_min",
        [
            "invalid",
            "",
            "3",
            (3,),
            3.11,
            None,
            (3, True, 0),
        ],
    )
    def test_invalid_min_version_returns_fail_result(self, bad_min: Any) -> None:
        result = check_python_version(
            min_version=bad_min,
            version_provider=lambda: (3, 12, 0),
        )

        assert result.name == CHECK_NAME
        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert result.details["detected_version"] is None
        assert result.details["supported"] is False
        assert "error" in result.details
        assert json.loads(result.to_json())["status"] == "fail"

    def test_provider_exception_is_handled_gracefully(self) -> None:
        def exploding_provider() -> Any:
            raise RuntimeError("interpreter probe failed")

        result = check_python_version(
            min_version="3.11.0",
            version_provider=exploding_provider,
        )

        assert result.status is CheckStatus.FAIL
        assert "interpreter probe failed" in result.message
        assert result.details is not None
        assert result.details["error"] == "RuntimeError: interpreter probe failed"
        assert result.details["supported"] is False

    def test_parse_version_strips_whitespace(self) -> None:
        assert parse_version("  3.12.5  ") == (3, 12, 5)
        assert parse_version(" 3.11 ") == (3, 11, 0)
