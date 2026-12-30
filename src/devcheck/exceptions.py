"""Domain exception hierarchy for ``devcheck``."""

from __future__ import annotations

__all__ = [
    "ConfigError",
    "ConfigFileNotFoundError",
    "ConfigParseError",
    "ConfigValidationError",
    "DevCheckError",
    "ReportError",
    "ReportWriteError",
]


class DevCheckError(Exception):
    """Base exception for all ``devcheck`` domain errors."""


class ConfigError(DevCheckError):
    """Base exception for configuration loading and validation failures."""


class ConfigFileNotFoundError(ConfigError):
    """Raised when a configured TOML file path does not exist."""


class ConfigParseError(ConfigError):
    """Raised when a configuration file contains malformed TOML syntax."""


class ConfigValidationError(ConfigError):
    """Raised when parsed configuration violates schema or value constraints."""


class ReportError(DevCheckError):
    """Base exception for diagnostic report rendering and output errors."""


class ReportWriteError(ReportError):
    """Raised when a report file cannot be written to the target path."""
