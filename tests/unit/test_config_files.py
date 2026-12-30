"""Unit tests for :mod:`devcheck.checks.config_files`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from devcheck.checks.config_files import check_config_file
from devcheck.models import CheckStatus

pytestmark = pytest.mark.unit


class TestConfigFileCheck:
    """Tests covering existence, syntax formats, errors, Unicode, and spaces."""

    def test_existing_file_without_format_passes(self, tmp_path: Path) -> None:
        cfg = tmp_path / "settings.ini"
        cfg.write_text("[app]\nname = demo\n", encoding="utf-8")

        result = check_config_file(str(cfg))

        assert result.name == f"config_file:{cfg}"
        assert result.status is CheckStatus.PASS
        assert result.details == {
            "path": str(cfg),
            "format": None,
            "required": True,
            "exists": True,
        }

    def test_valid_toml_file_passes(self, tmp_path: Path) -> None:
        cfg = tmp_path / "app.toml"
        cfg.write_text('[service]\nname = "devcheck"\n', encoding="utf-8")

        result = check_config_file(str(cfg), file_format="toml")

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["valid"] is True

    def test_valid_json_file_passes(self, tmp_path: Path) -> None:
        cfg = tmp_path / "app.json"
        cfg.write_text('{"enabled": true}\n', encoding="utf-8")

        result = check_config_file(str(cfg), file_format="json")

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["valid"] is True

    def test_invalid_json_file_fails(self, tmp_path: Path) -> None:
        cfg = tmp_path / "bad.json"
        cfg.write_text("{not valid json", encoding="utf-8")

        result = check_config_file(str(cfg), file_format="json")

        assert result.status is CheckStatus.FAIL
        assert "failed json validation" in result.message
        assert result.details is not None
        assert result.details["valid"] is False
        assert "JSONDecodeError" in result.details["error"]

    def test_missing_required_file_fails(self, tmp_path: Path) -> None:
        result = check_config_file(str(tmp_path / "missing.toml"), required=True)
        assert result.status is CheckStatus.FAIL
        assert "does not exist" in result.message

    def test_missing_optional_file_warns(self, tmp_path: Path) -> None:
        result = check_config_file(str(tmp_path / "missing.toml"), required=False)
        assert result.status is CheckStatus.WARNING
        assert "Optional" in result.message

    def test_directory_path_fails(self, tmp_path: Path) -> None:
        result = check_config_file(str(tmp_path), file_format="toml")
        assert result.status is CheckStatus.FAIL
        assert "not a regular file" in result.message

    def test_unsupported_format_fails(self, tmp_path: Path) -> None:
        cfg = tmp_path / "app.yaml"
        cfg.write_text("key: value\n", encoding="utf-8")

        result = check_config_file(str(cfg), file_format="yaml")

        assert result.status is CheckStatus.FAIL
        assert "Unsupported config file format" in result.message

    def test_os_error_accessing_path_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def denied_exists(_self: Path) -> bool:
            raise PermissionError("access denied")

        monkeypatch.setattr(Path, "exists", denied_exists)

        result = check_config_file(str(tmp_path / "locked.toml"))

        assert result.status is CheckStatus.FAIL
        assert "Unable to access config file" in result.message

    def test_unicode_and_spaces_in_path(self, tmp_path: Path) -> None:
        nested = tmp_path / "my config folder" / "café_配置"
        nested.mkdir(parents=True)
        cfg = nested / "settings file.json"
        cfg.write_text('{"ok": true}\n', encoding="utf-8")

        result: Any = check_config_file(str(cfg), file_format="json")

        assert result.status is CheckStatus.PASS
        assert result.details["valid"] is True
