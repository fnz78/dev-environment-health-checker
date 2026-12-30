"""Unit tests for :mod:`devcheck.config`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from devcheck.checks.tools_check import DEFAULT_TOOLS
from devcheck.config import (
    DEFAULT_SECRET_NAMES,
    load_config,
    parse_config_mapping,
)
from devcheck.exceptions import (
    ConfigError,
    ConfigFileNotFoundError,
    ConfigParseError,
    ConfigValidationError,
)

pytestmark = pytest.mark.unit


def _write_toml(tmp_path: Path, content: str, name: str = "devcheck.toml") -> Path:
    cfg = tmp_path / name
    cfg.write_text(content, encoding="utf-8")
    return cfg


class TestValidConfigurations:
    """Tests for valid TOML configs and default handling for omitted optional sections."""

    def test_valid_full_configuration(self, tmp_path: Path) -> None:
        cfg_path = _write_toml(
            tmp_path,
            """
[python]
min_version = "3.11"
max_version = "3.14.9"

[disk]
[[disk.paths]]
path = "."
min_free_gb = 3.5

[env]
required = ["PATH", "HOME"]
optional = ["DEBUG"]
secret_names = ["TOKEN", "API_KEY"]

[[tools]]
name = "git"
command = "git"
version_args = ["--version"]
required = true
timeout_seconds = 4.0

[[tools]]
name = "custom-cli"
command = "custom-cli"
executable_path = "/opt/bin/custom-cli"
required = false

[config_files]
[[config_files.files]]
path = "pyproject.toml"
format = "toml"
required = true

[executables]
[[executables.paths]]
name = "project-python"
path = ".venv/bin/python"
required = false

[report]
format = "json"
include_timestamp = false
strict = true
""",
        )

        config = load_config(cfg_path)

        assert config.source_path == cfg_path
        assert config.python.min_version == "3.11.0"
        assert config.python.max_version == "3.14.9"
        assert len(config.disk_paths) == 1
        assert config.disk_paths[0].path == "."
        assert config.disk_paths[0].min_free_gb == 3.5
        assert config.env.required == ("PATH", "HOME")
        assert config.env.optional == ("DEBUG",)
        assert config.env.secret_names == ("TOKEN", "API_KEY")
        assert len(config.tools) == 2
        assert config.tools[0].name == "git"
        assert config.tools[0].timeout_seconds == 4.0
        assert config.tools[1].executable_path == "/opt/bin/custom-cli"
        assert len(config.config_files) == 1
        assert config.config_files[0].format == "toml"
        assert len(config.executables) == 1
        assert config.report.format == "json"
        assert config.report.include_timestamp is False
        assert config.report.strict is True

    def test_optional_sections_omitted_receive_defaults(self, tmp_path: Path) -> None:
        cfg_path = _write_toml(tmp_path, '[python]\nmin_version = "3.11.0"\n')

        config = load_config(cfg_path)

        assert config.python.min_version == "3.11.0"
        assert config.python.max_version is None
        assert config.disk_paths == ()
        assert config.env.required == ()
        assert config.env.optional == ()
        assert config.env.secret_names == DEFAULT_SECRET_NAMES
        assert config.tools == DEFAULT_TOOLS
        assert config.config_files == ()
        assert config.executables == ()
        assert config.report.format == "terminal"
        assert config.report.include_timestamp is True
        assert config.report.strict is False

    def test_repository_example_toml_is_valid(self) -> None:
        example_path = Path(__file__).resolve().parents[2] / "examples" / "devcheck.example.toml"
        config = load_config(example_path)
        assert config.python.min_version == "3.11.0"
        assert len(config.tools) >= 4

    def test_syntactically_valid_nonexistent_disk_path_is_allowed_by_config(
        self, tmp_path: Path
    ) -> None:
        # Syntactically valid disk path that happens not to exist must NOT be
        # conflated with invalid TOML syntax or malformed config.
        cfg_path = _write_toml(
            tmp_path,
            """
[python]
min_version = "3.11.0"

[disk]
[[disk.paths]]
path = "/definitely/nonexistent/path/for/check"
min_free_gb = 1.0
""",
        )

        config = load_config(cfg_path)
        assert config.disk_paths[0].path == "/definitely/nonexistent/path/for/check"


class TestFileAndParseErrors:
    """Tests separating missing files from malformed TOML syntax errors."""

    def test_missing_configuration_file_raises_not_found(self, tmp_path: Path) -> None:
        missing = tmp_path / "missing-config.toml"

        with pytest.raises(ConfigFileNotFoundError, match="not found") as exc_info:
            load_config(missing)

        assert not isinstance(exc_info.value, ConfigParseError)

    def test_malformed_toml_raises_parse_error(self, tmp_path: Path) -> None:
        bad_toml = _write_toml(tmp_path, '[python\nmin_version = "3.11.0"\n')

        with pytest.raises(ConfigParseError, match="Malformed TOML") as exc_info:
            load_config(bad_toml)

        assert not isinstance(exc_info.value, ConfigFileNotFoundError)

    def test_invalid_utf8_raises_parse_error(self, tmp_path: Path) -> None:
        bad_bytes = tmp_path / "bad-utf8.toml"
        bad_bytes.write_bytes(b"\xff\xfe\x00\x00")

        with pytest.raises(ConfigParseError, match="not valid UTF-8"):
            load_config(bad_bytes)

    def test_directory_as_config_path_raises_config_error(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="directory"):
            load_config(tmp_path)

    @pytest.mark.parametrize("bad_path", ["", "   ", "bad\x00file.toml", 123])
    def test_invalid_config_file_path_raises_validation_error(self, bad_path: Any) -> None:
        with pytest.raises(ConfigValidationError, match="Configuration file path"):
            load_config(bad_path)


class TestSchemaValidation:
    """Tests ensuring invalid config values fail strictly without silent defaults."""

    def test_missing_required_section_raises_validation_error(self, tmp_path: Path) -> None:
        cfg_path = _write_toml(tmp_path, '[env]\nrequired = ["PATH"]\n')

        with pytest.raises(ConfigValidationError, match=r"Missing required.*\[python\]"):
            load_config(cfg_path)

    def test_unknown_top_level_section_raises_validation_error(self) -> None:
        with pytest.raises(ConfigValidationError, match="Unknown configuration key"):
            parse_config_mapping({"python": {"min_version": "3.11.0"}, "pythn": {}})

    @pytest.mark.parametrize(
        "bad_version",
        ["not-a-version", "", "3", "3.11.x", 3.11, None],
    )
    def test_invalid_python_version_raises_validation_error(self, bad_version: Any) -> None:
        with pytest.raises(ConfigValidationError, match=r"python\.min_version"):
            parse_config_mapping({"python": {"min_version": bad_version}})

    def test_python_max_version_below_min_version_raises_validation_error(self) -> None:
        with pytest.raises(ConfigValidationError, match="max_version"):
            parse_config_mapping({"python": {"min_version": "3.12.0", "max_version": "3.11.0"}})

    @pytest.mark.parametrize("bad_path", ["", "   ", "bad\x00path", 42])
    def test_invalid_disk_path_raises_validation_error(self, bad_path: Any) -> None:
        with pytest.raises(ConfigValidationError, match=r"disk\.paths\[0\]\.path"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "disk": {"paths": [{"path": bad_path, "min_free_gb": 1.0}]},
                }
            )

    @pytest.mark.parametrize(
        "bad_threshold",
        [-1.0, float("nan"), float("inf"), True, "2.0"],
    )
    def test_invalid_disk_threshold_raises_validation_error(self, bad_threshold: Any) -> None:
        with pytest.raises(ConfigValidationError, match=r"disk\.paths\[0\]\.min_free_gb"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "disk": {"paths": [{"path": ".", "min_free_gb": bad_threshold}]},
                }
            )

    @pytest.mark.parametrize("bad_name", ["", "   ", "FOO=BAR", "FOO\x00BAR", 99])
    def test_invalid_env_var_name_raises_validation_error(self, bad_name: Any) -> None:
        with pytest.raises(ConfigValidationError, match=r"env\.required\[0\]"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "env": {"required": [bad_name]},
                }
            )

    def test_invalid_tool_configurations_raise_validation_error(self) -> None:
        # Missing command
        with pytest.raises(ConfigValidationError, match=r"tools\[0\]\.command"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "tools": [{"name": "git"}],
                }
            )

        # Duplicate tool name (case-insensitive)
        with pytest.raises(ConfigValidationError, match="Duplicate tool name"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "tools": [
                        {"name": "git", "command": "git"},
                        {"name": "GIT", "command": "git"},
                    ],
                }
            )

        # Invalid executable_path syntax
        with pytest.raises(ConfigValidationError, match="executable_path"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "tools": [{"name": "git", "command": "git", "executable_path": "   "}],
                }
            )

        # Non-positive timeout
        with pytest.raises(ConfigValidationError, match="timeout_seconds"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "tools": [{"name": "git", "command": "git", "timeout_seconds": 0}],
                }
            )

    def test_invalid_report_format_raises_validation_error(self) -> None:
        with pytest.raises(ConfigValidationError, match=r"report\.format"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "report": {"format": "xml"},
                }
            )

    def test_invalid_config_file_format_raises_validation_error(self) -> None:
        with pytest.raises(ConfigValidationError, match=r"config_files\.files\[0\]\.format"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "config_files": {"files": [{"path": "cfg.yaml", "format": "yaml"}]},
                }
            )

    def test_empty_config_file_raises_validation_error(self, tmp_path: Path) -> None:
        empty = _write_toml(tmp_path, "")
        with pytest.raises(ConfigValidationError, match=r"Missing required.*\[python\]"):
            load_config(empty)

    def test_unicode_and_spaces_in_config_file_path(self, tmp_path: Path) -> None:
        folder = tmp_path / "My Configs" / "dév_設定"
        folder.mkdir(parents=True)
        cfg = _write_toml(folder, '[python]\nmin_version = "3.11.0"\n', name="dev check.toml")

        config = load_config(cfg)
        assert config.source_path == cfg
        assert config.python.min_version == "3.11.0"

    def test_config_read_os_error_raises_config_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _write_toml(tmp_path, '[python]\nmin_version = "3.11.0"\n')

        def denied_read(_self: Path) -> bytes:
            raise PermissionError("access denied")

        monkeypatch.setattr(Path, "read_bytes", denied_read)

        with pytest.raises(ConfigError, match="Unable to read configuration file"):
            load_config(cfg)

    def test_missing_and_wrong_type_fields_raise_validation_error(self) -> None:
        with pytest.raises(ConfigValidationError, match="Configuration root must be a TOML table"):
            parse_config_mapping(["not", "a", "table"])  # type: ignore[arg-type]

        with pytest.raises(ConfigValidationError, match=r"python\.min_version"):
            parse_config_mapping({"python": {}})

        with pytest.raises(ConfigValidationError, match="must be a list"):
            parse_config_mapping({"python": {"min_version": "3.11.0"}, "tools": "git"})

        with pytest.raises(ConfigValidationError, match="must be a boolean"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "report": {"strict": "yes"},
                }
            )

        with pytest.raises(ConfigValidationError, match="must be a TOML table"):
            parse_config_mapping({"python": "3.11.0"})

        with pytest.raises(ConfigValidationError, match=r"disk\.paths\[0\]\.path"):
            parse_config_mapping({"python": {"min_version": "3.11.0"}, "disk": {"paths": [{}]}})

        with pytest.raises(ConfigValidationError, match=r"tools\[0\]\.name"):
            parse_config_mapping(
                {"python": {"min_version": "3.11.0"}, "tools": [{"command": "git"}]}
            )

        with pytest.raises(ConfigValidationError, match=r"tools\[0\]\.version_args\[0\]"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "tools": [{"name": "git", "command": "git", "version_args": [123]}],
                }
            )

        with pytest.raises(ConfigValidationError, match=r"config_files\.files\[0\]\.path"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "config_files": {"files": [{}]},
                }
            )

        with pytest.raises(ConfigValidationError, match=r"executables\.paths\[0\]\.name"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "executables": {"paths": [{"path": "/bin/sh"}]},
                }
            )

        with pytest.raises(ConfigValidationError, match=r"executables\.paths\[0\]\.path"):
            parse_config_mapping(
                {
                    "python": {"min_version": "3.11.0"},
                    "executables": {"paths": [{"name": "sh"}]},
                }
            )

        # Empty optional table sections should cleanly return empty tuples.
        minimal = parse_config_mapping(
            {
                "python": {"min_version": "3.11.0"},
                "disk": {},
                "config_files": {},
                "executables": {},
            }
        )
        assert minimal.disk_paths == ()
        assert minimal.config_files == ()
        assert minimal.executables == ()
