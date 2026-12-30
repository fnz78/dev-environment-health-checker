"""Unit tests for :mod:`devcheck.checks.environment_check`."""

from __future__ import annotations

import json
from typing import Any

import pytest

from devcheck.checks.environment_check import (
    check_environment_variable,
    check_environment_variables,
)
from devcheck.models import CheckStatus

pytestmark = pytest.mark.unit


class TestEnvironmentVariableCheck:
    """Tests for single environment variable inspection and secret redaction."""

    def test_required_variable_exists(self, monkeypatch: pytest.MonkeyPatch) -> None:
        secret = "sk-super-secret-value-998877"
        monkeypatch.setenv("API_TOKEN", secret)

        result = check_environment_variable("API_TOKEN", required=True)

        assert result.name == "env:API_TOKEN"
        assert result.status is CheckStatus.PASS
        assert result.details == {
            "variable": "API_TOKEN",
            "required": True,
            "exists": True,
            "is_empty": False,
            "redacted": True,
        }
        assert secret not in result.message
        assert secret not in result.to_json()

    def test_required_variable_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("MISSING_REQUIRED_VAR", raising=False)

        result = check_environment_variable("MISSING_REQUIRED_VAR", required=True)

        assert result.status is CheckStatus.FAIL
        assert "not set" in result.message
        assert result.details == {
            "variable": "MISSING_REQUIRED_VAR",
            "required": True,
            "exists": False,
            "is_empty": None,
            "redacted": True,
        }

    @pytest.mark.parametrize("empty_value", ["", "   \t\n"])
    def test_variable_exists_but_is_empty(
        self, monkeypatch: pytest.MonkeyPatch, empty_value: str
    ) -> None:
        monkeypatch.setenv("EMPTY_REQUIRED_VAR", empty_value)

        result = check_environment_variable("EMPTY_REQUIRED_VAR", required=True)

        assert result.status is CheckStatus.FAIL
        assert "empty" in result.message
        assert result.details == {
            "variable": "EMPTY_REQUIRED_VAR",
            "required": True,
            "exists": True,
            "is_empty": True,
            "redacted": True,
        }

    def test_optional_variable_missing_returns_warning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPTIONAL_CACHE_DIR", raising=False)

        result = check_environment_variable("OPTIONAL_CACHE_DIR", required=False)

        assert result.status is CheckStatus.WARNING
        assert "Optional" in result.message
        assert "not set" in result.message
        assert result.details is not None
        assert result.details["required"] is False
        assert result.details["exists"] is False

    def test_optional_variable_empty_returns_warning(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OPTIONAL_EMPTY", "")

        result = check_environment_variable("OPTIONAL_EMPTY", required=False)

        assert result.status is CheckStatus.WARNING
        assert result.details is not None
        assert result.details["exists"] is True
        assert result.details["is_empty"] is True

    def test_secret_value_never_appears_in_json_output(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secrets = {
            "DB_PASSWORD": "ultra-secret-db-password-42!",
            "AWS_SECRET_ACCESS_KEY": "AKIA_FAKE_SECRET_KEY_123456",
            "GITHUB_TOKEN": "ghp_secretTokenNeverExpose999",
        }
        for key, value in secrets.items():
            monkeypatch.setenv(key, value)

        results = check_environment_variables(
            required=["DB_PASSWORD", "AWS_SECRET_ACCESS_KEY"],
            optional=["GITHUB_TOKEN"],
        )

        combined_json = json.dumps([r.to_dict() for r in results], sort_keys=True)
        for secret in secrets.values():
            assert secret not in combined_json

    def test_multiple_variables_deterministic_and_required_takes_precedence(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("Z_SET", "value-z")
        monkeypatch.delenv("A_MISSING", raising=False)
        monkeypatch.delenv("M_OVERLAP", raising=False)
        monkeypatch.setenv("B_EMPTY", "")

        results = check_environment_variables(
            required=["Z_SET", "A_MISSING", "M_OVERLAP", "Z_SET"],
            optional=["M_OVERLAP", "B_EMPTY"],
        )

        assert [r.name for r in results] == [
            "env:A_MISSING",
            "env:B_EMPTY",
            "env:M_OVERLAP",
            "env:Z_SET",
        ]
        by_name = {r.name: r for r in results}
        assert by_name["env:Z_SET"].status is CheckStatus.PASS
        assert by_name["env:A_MISSING"].status is CheckStatus.FAIL
        assert by_name["env:B_EMPTY"].status is CheckStatus.WARNING
        # Overlap must keep required=True precedence (FAIL, not WARNING).
        assert by_name["env:M_OVERLAP"].status is CheckStatus.FAIL
        assert by_name["env:M_OVERLAP"].details is not None
        assert by_name["env:M_OVERLAP"].details["required"] is True

    @pytest.mark.parametrize("bad_name", ["", "   ", "FOO=BAR", "FOO\x00BAR", None, 42])
    def test_invalid_variable_name_returns_fail_result(self, bad_name: Any) -> None:
        result = check_environment_variable(bad_name, required=True, env={})

        assert result.name == "env:<invalid>"
        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert result.details["redacted"] is True
        assert "Invalid environment variable configuration" in result.message
