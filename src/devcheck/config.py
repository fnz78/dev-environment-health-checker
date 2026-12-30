"""TOML configuration loading and strict validation for ``devcheck``.

Loads configuration files using Python's standard library ``tomllib`` module,
validates required sections and field constraints, supplies documented defaults
for omitted optional sections, and raises specific :mod:`devcheck.exceptions`
errors without ever silently falling back on invalid input.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from devcheck.checks.disk_check import DEFAULT_MIN_FREE_GB, DiskCheckTarget
from devcheck.checks.python_check import parse_version
from devcheck.checks.tools_check import DEFAULT_TIMEOUT_SECONDS, DEFAULT_TOOLS, ToolSpec
from devcheck.exceptions import (
    ConfigError,
    ConfigFileNotFoundError,
    ConfigParseError,
    ConfigValidationError,
)

__all__ = [
    "ALLOWED_CONFIG_FORMATS",
    "ALLOWED_REPORT_FORMATS",
    "DEFAULT_SECRET_NAMES",
    "REQUIRED_SECTIONS",
    "AppConfig",
    "ConfigFileTarget",
    "EnvConfig",
    "ExecutableTarget",
    "PythonConfig",
    "ReportConfig",
    "load_config",
    "parse_config_mapping",
]

REQUIRED_SECTIONS: tuple[str, ...] = ("python",)
ALLOWED_SECTIONS: frozenset[str] = frozenset(
    {"python", "disk", "env", "tools", "config_files", "executables", "report"}
)
ALLOWED_REPORT_FORMATS: frozenset[str] = frozenset({"terminal", "json"})
ALLOWED_CONFIG_FORMATS: frozenset[str] = frozenset({"toml", "json"})
DEFAULT_SECRET_NAMES: tuple[str, ...] = ("API_KEY", "TOKEN", "SECRET", "PASSWORD")


@dataclass(frozen=True, slots=True)
class PythonConfig:
    """Configuration for the Python runtime check."""

    min_version: str
    max_version: str | None = None


@dataclass(frozen=True, slots=True)
class EnvConfig:
    """Configuration for environment-variable checks."""

    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    secret_names: tuple[str, ...] = DEFAULT_SECRET_NAMES


@dataclass(frozen=True, slots=True)
class ConfigFileTarget:
    """Configuration for validating a target config file."""

    path: str
    format: str | None = None
    required: bool = True


@dataclass(frozen=True, slots=True)
class ExecutableTarget:
    """Configuration for validating an explicit executable path."""

    name: str
    path: str
    required: bool = True


@dataclass(frozen=True, slots=True)
class ReportConfig:
    """Configuration controlling report rendering defaults."""

    format: str = "terminal"
    include_timestamp: bool = True
    strict: bool = False


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Validated top-level application configuration."""

    python: PythonConfig
    disk_paths: tuple[DiskCheckTarget, ...] = ()
    env: EnvConfig = field(default_factory=EnvConfig)
    tools: tuple[ToolSpec, ...] = DEFAULT_TOOLS
    config_files: tuple[ConfigFileTarget, ...] = ()
    executables: tuple[ExecutableTarget, ...] = ()
    report: ReportConfig = field(default_factory=ReportConfig)
    source_path: Path | None = None


def _reject_unknown_keys(
    mapping: Mapping[str, Any],
    allowed: frozenset[str],
    context: str,
) -> None:
    unknown = sorted(set(mapping.keys()) - allowed)
    if unknown:
        keys = ", ".join(unknown)
        raise ConfigValidationError(f"Unknown configuration key(s) in {context}: {keys}.")


def _require_table(value: Any, context: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ConfigValidationError(f"{context} must be a TOML table, got {type(value).__name__}.")
    return value


def _require_list(value: Any, context: str) -> list[Any]:
    if not isinstance(value, list):
        raise ConfigValidationError(f"{context} must be a list, got {type(value).__name__}.")
    return value


def _require_bool(value: Any, context: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigValidationError(f"{context} must be a boolean, got {type(value).__name__}.")
    return value


def _require_non_empty_str(value: Any, context: str, *, allow_null: bool = False) -> str:
    if not isinstance(value, str):
        raise ConfigValidationError(f"{context} must be a string, got {type(value).__name__}.")
    cleaned = value.strip()
    if not cleaned:
        raise ConfigValidationError(f"{context} must not be empty.")
    if not allow_null and "\x00" in cleaned:
        raise ConfigValidationError(f"{context} must not contain null bytes.")
    return cleaned


def _require_non_negative_number(value: Any, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigValidationError(
            f"{context} must be a non-negative number, got {type(value).__name__}."
        )
    result = float(value)
    if not math.isfinite(result) or result < 0.0:
        raise ConfigValidationError(f"{context} must be finite and non-negative, got {value!r}.")
    return result


def _require_positive_number(value: Any, context: str) -> float:
    result = _require_non_negative_number(value, context)
    if result <= 0.0:
        raise ConfigValidationError(f"{context} must be greater than zero, got {value!r}.")
    return result


def _validate_path_syntax(value: Any, context: str) -> str:
    """Validate path syntax without requiring the target path to exist on disk."""
    return _require_non_empty_str(value, context)


def _validate_env_var_name(value: Any, context: str) -> str:
    name = _require_non_empty_str(value, context)
    if "=" in name:
        raise ConfigValidationError(f"{context} must not contain '='.")
    return name


def _validate_version_str(value: Any, context: str) -> tuple[str, tuple[int, int, int]]:
    if not isinstance(value, str):
        raise ConfigValidationError(
            f"{context} must be a version string, got {type(value).__name__}."
        )
    cleaned = value.strip()
    try:
        parsed = parse_version(cleaned)
    except ValueError as exc:
        raise ConfigValidationError(f"Invalid {context}: {exc}") from exc
    return f"{parsed[0]}.{parsed[1]}.{parsed[2]}", parsed


def _parse_python_section(raw: Any) -> PythonConfig:
    table = _require_table(raw, "[python]")
    _reject_unknown_keys(table, frozenset({"min_version", "max_version"}), "[python]")
    if "min_version" not in table:
        raise ConfigValidationError("Missing required field 'python.min_version'.")

    min_text, min_tuple = _validate_version_str(table["min_version"], "python.min_version")
    max_text: str | None = None
    if "max_version" in table:
        max_text, max_tuple = _validate_version_str(table["max_version"], "python.max_version")
        if max_tuple < min_tuple:
            raise ConfigValidationError(
                f"python.max_version ({max_text}) must not be lower than "
                f"python.min_version ({min_text})."
            )
    return PythonConfig(min_version=min_text, max_version=max_text)


def _parse_disk_section(raw: Any) -> tuple[DiskCheckTarget, ...]:
    table = _require_table(raw, "[disk]")
    _reject_unknown_keys(table, frozenset({"paths"}), "[disk]")
    if "paths" not in table:
        return ()

    raw_paths = _require_list(table["paths"], "disk.paths")
    targets: list[DiskCheckTarget] = []
    for index, entry in enumerate(raw_paths):
        ctx = f"disk.paths[{index}]"
        entry_table = _require_table(entry, ctx)
        _reject_unknown_keys(entry_table, frozenset({"path", "min_free_gb"}), ctx)
        if "path" not in entry_table:
            raise ConfigValidationError(f"Missing required field '{ctx}.path'.")
        path_value = _validate_path_syntax(entry_table["path"], f"{ctx}.path")
        threshold = DEFAULT_MIN_FREE_GB
        if "min_free_gb" in entry_table:
            threshold = _require_non_negative_number(
                entry_table["min_free_gb"], f"{ctx}.min_free_gb"
            )
        targets.append(DiskCheckTarget(path=path_value, min_free_gb=threshold))
    return tuple(targets)


def _parse_env_section(raw: Any) -> EnvConfig:
    table = _require_table(raw, "[env]")
    _reject_unknown_keys(table, frozenset({"required", "optional", "secret_names"}), "[env]")

    def _parse_name_list(
        key: str, default: tuple[str, ...], *, check_env_name: bool
    ) -> tuple[str, ...]:
        if key not in table:
            return default
        raw_list = _require_list(table[key], f"env.{key}")
        parsed: list[str] = []
        for index, item in enumerate(raw_list):
            ctx = f"env.{key}[{index}]"
            if check_env_name:
                parsed.append(_validate_env_var_name(item, ctx))
            else:
                parsed.append(_require_non_empty_str(item, ctx))
        return tuple(parsed)

    required = _parse_name_list("required", (), check_env_name=True)
    optional = _parse_name_list("optional", (), check_env_name=True)
    secret_names = _parse_name_list("secret_names", DEFAULT_SECRET_NAMES, check_env_name=False)
    return EnvConfig(required=required, optional=optional, secret_names=secret_names)


def _parse_tools_section(raw: Any) -> tuple[ToolSpec, ...]:
    raw_tools = _require_list(raw, "tools")
    allowed = frozenset(
        {"name", "command", "version_args", "required", "executable_path", "timeout_seconds"}
    )
    specs: list[ToolSpec] = []
    seen_names: set[str] = set()

    for index, entry in enumerate(raw_tools):
        ctx = f"tools[{index}]"
        table = _require_table(entry, ctx)
        _reject_unknown_keys(table, allowed, ctx)

        if "name" not in table:
            raise ConfigValidationError(f"Missing required field '{ctx}.name'.")
        if "command" not in table:
            raise ConfigValidationError(f"Missing required field '{ctx}.command'.")

        name = _require_non_empty_str(table["name"], f"{ctx}.name")
        lower_name = name.lower()
        if lower_name in seen_names:
            raise ConfigValidationError(f"Duplicate tool name '{name}' in {ctx}.name.")
        seen_names.add(lower_name)

        command = _require_non_empty_str(table["command"], f"{ctx}.command")

        version_args: tuple[str, ...] = ("--version",)
        if "version_args" in table:
            raw_args = _require_list(table["version_args"], f"{ctx}.version_args")
            validated_args: list[str] = []
            for arg_idx, arg in enumerate(raw_args):
                if not isinstance(arg, str) or "\x00" in arg:
                    raise ConfigValidationError(
                        f"{ctx}.version_args[{arg_idx}] must be a string without null bytes."
                    )
                validated_args.append(arg)
            version_args = tuple(validated_args)

        required = (
            _require_bool(table["required"], f"{ctx}.required") if "required" in table else False
        )

        executable_path: str | None = None
        if "executable_path" in table:
            executable_path = _validate_path_syntax(
                table["executable_path"], f"{ctx}.executable_path"
            )

        timeout_seconds = DEFAULT_TIMEOUT_SECONDS
        if "timeout_seconds" in table:
            timeout_seconds = _require_positive_number(
                table["timeout_seconds"], f"{ctx}.timeout_seconds"
            )

        specs.append(
            ToolSpec(
                name=name,
                command=command,
                version_args=version_args,
                required=required,
                executable_path=executable_path,
                timeout_seconds=timeout_seconds,
            )
        )
    return tuple(specs)


def _parse_config_files_section(raw: Any) -> tuple[ConfigFileTarget, ...]:
    table = _require_table(raw, "[config_files]")
    _reject_unknown_keys(table, frozenset({"files"}), "[config_files]")
    if "files" not in table:
        return ()

    raw_files = _require_list(table["files"], "config_files.files")
    targets: list[ConfigFileTarget] = []
    for index, entry in enumerate(raw_files):
        ctx = f"config_files.files[{index}]"
        entry_table = _require_table(entry, ctx)
        _reject_unknown_keys(entry_table, frozenset({"path", "format", "required"}), ctx)
        if "path" not in entry_table:
            raise ConfigValidationError(f"Missing required field '{ctx}.path'.")
        path_value = _validate_path_syntax(entry_table["path"], f"{ctx}.path")
        fmt: str | None = None
        if "format" in entry_table:
            fmt = _require_non_empty_str(entry_table["format"], f"{ctx}.format").lower()
            if fmt not in ALLOWED_CONFIG_FORMATS:
                allowed = ", ".join(sorted(ALLOWED_CONFIG_FORMATS))
                raise ConfigValidationError(
                    f"Invalid {ctx}.format {fmt!r}; expected one of: {allowed}."
                )
        required = (
            _require_bool(entry_table["required"], f"{ctx}.required")
            if "required" in entry_table
            else True
        )
        targets.append(ConfigFileTarget(path=path_value, format=fmt, required=required))
    return tuple(targets)


def _parse_executables_section(raw: Any) -> tuple[ExecutableTarget, ...]:
    table = _require_table(raw, "[executables]")
    _reject_unknown_keys(table, frozenset({"paths"}), "[executables]")
    if "paths" not in table:
        return ()

    raw_paths = _require_list(table["paths"], "executables.paths")
    targets: list[ExecutableTarget] = []
    for index, entry in enumerate(raw_paths):
        ctx = f"executables.paths[{index}]"
        entry_table = _require_table(entry, ctx)
        _reject_unknown_keys(entry_table, frozenset({"name", "path", "required"}), ctx)
        if "name" not in entry_table:
            raise ConfigValidationError(f"Missing required field '{ctx}.name'.")
        if "path" not in entry_table:
            raise ConfigValidationError(f"Missing required field '{ctx}.path'.")
        name = _require_non_empty_str(entry_table["name"], f"{ctx}.name")
        path_value = _validate_path_syntax(entry_table["path"], f"{ctx}.path")
        required = (
            _require_bool(entry_table["required"], f"{ctx}.required")
            if "required" in entry_table
            else True
        )
        targets.append(ExecutableTarget(name=name, path=path_value, required=required))
    return tuple(targets)


def _parse_report_section(raw: Any) -> ReportConfig:
    table = _require_table(raw, "[report]")
    _reject_unknown_keys(table, frozenset({"format", "include_timestamp", "strict"}), "[report]")

    fmt = "terminal"
    if "format" in table:
        fmt = _require_non_empty_str(table["format"], "report.format").lower()
        if fmt not in ALLOWED_REPORT_FORMATS:
            allowed = ", ".join(sorted(ALLOWED_REPORT_FORMATS))
            raise ConfigValidationError(
                f"Invalid report.format {fmt!r}; expected one of: {allowed}."
            )

    include_timestamp = (
        _require_bool(table["include_timestamp"], "report.include_timestamp")
        if "include_timestamp" in table
        else True
    )
    strict = _require_bool(table["strict"], "report.strict") if "strict" in table else False
    return ReportConfig(format=fmt, include_timestamp=include_timestamp, strict=strict)


def parse_config_mapping(
    data: Mapping[str, Any],
    *,
    source_path: Path | None = None,
) -> AppConfig:
    """Validate a parsed TOML mapping and return an immutable :class:`AppConfig`.

    Optional sections omitted from ``data`` receive documented defaults.
    Missing required sections or invalid values always raise
    :class:`ConfigValidationError`.
    """
    if not isinstance(data, Mapping):
        raise ConfigValidationError(
            f"Configuration root must be a TOML table, got {type(data).__name__}."
        )

    _reject_unknown_keys(data, ALLOWED_SECTIONS, "configuration root")

    for section in REQUIRED_SECTIONS:
        if section not in data:
            raise ConfigValidationError(f"Missing required configuration section '[{section}]'.")

    python_cfg = _parse_python_section(data["python"])
    disk_paths = _parse_disk_section(data["disk"]) if "disk" in data else ()
    env_cfg = _parse_env_section(data["env"]) if "env" in data else EnvConfig()
    tools = _parse_tools_section(data["tools"]) if "tools" in data else DEFAULT_TOOLS
    config_files = (
        _parse_config_files_section(data["config_files"]) if "config_files" in data else ()
    )
    executables = _parse_executables_section(data["executables"]) if "executables" in data else ()
    report_cfg = _parse_report_section(data["report"]) if "report" in data else ReportConfig()

    return AppConfig(
        python=python_cfg,
        disk_paths=disk_paths,
        env=env_cfg,
        tools=tools,
        config_files=config_files,
        executables=executables,
        report=report_cfg,
        source_path=source_path,
    )


def load_config(path: str | Path) -> AppConfig:
    """Load and strictly validate a TOML configuration file from ``path``.

    Raises:
        ConfigValidationError: If ``path`` is syntactically invalid or the
            parsed configuration violates schema/value constraints.
        ConfigFileNotFoundError: If ``path`` is syntactically valid but does
            not exist on disk.
        ConfigParseError: If the file contains malformed TOML syntax.
        ConfigError: If ``path`` is a directory or cannot be read.
    """
    if not isinstance(path, (str, Path)):
        raise ConfigValidationError(
            f"Configuration file path must be a str or Path, got {type(path).__name__}."
        )
    text = str(path).strip()
    if not text or "\x00" in text:
        raise ConfigValidationError("Configuration file path must be non-empty without null bytes.")

    config_path = Path(text).expanduser()

    try:
        raw_bytes = config_path.read_bytes()
    except FileNotFoundError as exc:
        raise ConfigFileNotFoundError(f"Configuration file not found: '{config_path}'.") from exc
    except IsADirectoryError as exc:
        raise ConfigError(
            f"Configuration path is a directory, not a file: '{config_path}'."
        ) from exc
    except OSError as exc:
        raise ConfigError(f"Unable to read configuration file '{config_path}': {exc}") from exc

    try:
        parsed = tomllib.loads(raw_bytes.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ConfigParseError(
            f"Configuration file '{config_path}' is not valid UTF-8: {exc.reason}."
        ) from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigParseError(
            f"Malformed TOML in configuration file '{config_path}': {exc}"
        ) from exc

    return parse_config_mapping(parsed, source_path=config_path)
