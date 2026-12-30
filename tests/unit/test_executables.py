"""Unit tests for :mod:`devcheck.checks.executables`."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from devcheck.checks.executables import check_executable_path
from devcheck.models import CheckStatus

pytestmark = pytest.mark.unit


class TestExecutablePathCheck:
    """Tests covering existence, file type, execute permission, Unicode, and spaces."""

    def test_existing_executable_passes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        exe = tmp_path / "tool"
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _m: True)

        result = check_executable_path("mytool", str(exe))

        assert result.name == "executable:mytool"
        assert result.status is CheckStatus.PASS
        assert result.details == {
            "name": "mytool",
            "path": str(exe),
            "required": True,
            "exists": True,
            "executable": True,
        }

    def test_missing_required_executable_fails(self, tmp_path: Path) -> None:
        result = check_executable_path("mytool", str(tmp_path / "missing"), required=True)
        assert result.status is CheckStatus.FAIL
        assert "does not exist" in result.message

    def test_missing_optional_executable_warns(self, tmp_path: Path) -> None:
        result = check_executable_path("mytool", str(tmp_path / "missing"), required=False)
        assert result.status is CheckStatus.WARNING
        assert "Optional" in result.message

    def test_directory_path_fails(self, tmp_path: Path) -> None:
        result = check_executable_path("dir-exe", str(tmp_path))
        assert result.status is CheckStatus.FAIL
        assert "not a file" in result.message

    def test_non_executable_file_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        exe = tmp_path / "script"
        exe.write_text("data", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _m: False)

        result = check_executable_path("script", str(exe))

        assert result.status is CheckStatus.FAIL
        assert "not executable" in result.message

    def test_os_error_accessing_path_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def denied_exists(_self: Path) -> bool:
            raise PermissionError("access denied")

        monkeypatch.setattr(Path, "exists", denied_exists)

        result = check_executable_path("locked", str(tmp_path / "locked"))

        assert result.status is CheckStatus.FAIL
        assert "Unable to access executable" in result.message

    def test_unicode_and_spaces_in_executable_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        nested = tmp_path / "Program Files" / "outil_日本語"
        nested.mkdir(parents=True)
        exe = nested / "my tool.exe"
        exe.write_text("binary", encoding="utf-8")
        monkeypatch.setattr(os, "access", lambda _p, _m: True)

        result = check_executable_path("unicode-tool", str(exe))

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["executable"] is True
