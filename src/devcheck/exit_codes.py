"""Process exit code definitions and report-to-exit-code policy for ``devcheck``.

Exit-code policy:
    - ``0`` (``OK``): All required diagnostic checks passed. Warning-only
      reports also return ``0`` as long as no check failed.
    - ``1`` (``CHECK_FAILED``): One or more diagnostic checks returned ``fail``.
    - ``2`` (``USAGE_OR_CONFIG_ERROR``): Invalid CLI arguments or configuration
      file errors (missing file, malformed TOML, or schema validation failure).
    - ``3`` (``INTERNAL_ERROR``): Unexpected internal application error or
      report file write failure.
"""

from __future__ import annotations

from enum import IntEnum

from devcheck.models import DiagnosticReport

__all__ = [
    "ExitCode",
    "exit_code_for_report",
]


class ExitCode(IntEnum):
    """Documented process exit codes returned by the ``devcheck`` CLI."""

    OK = 0
    CHECK_FAILED = 1
    USAGE_OR_CONFIG_ERROR = 2
    INTERNAL_ERROR = 3


def exit_code_for_report(report: DiagnosticReport) -> ExitCode:
    """Map a :class:`DiagnosticReport` to its process exit code.

    Warning-only reports return :attr:`ExitCode.OK` because no required checks
    failed.
    """
    if report.summary.failed > 0:
        return ExitCode.CHECK_FAILED
    return ExitCode.OK
