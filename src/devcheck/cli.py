"""Command-line interface entry point for ``devcheck``.

This module stays intentionally thin: it parses CLI flags with ``argparse``,
loads configuration, invokes the diagnostic runner, renders or writes the
report, routes streams cleanly, and returns documented process exit codes.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from devcheck import __version__
from devcheck.checks.disk_check import DiskCheckTarget
from devcheck.checks.python_check import DEFAULT_MIN_VERSION
from devcheck.checks.tools_check import DEFAULT_TOOLS
from devcheck.config import AppConfig, PythonConfig, load_config
from devcheck.exceptions import ConfigError, ReportWriteError
from devcheck.exit_codes import ExitCode, exit_code_for_report
from devcheck.reporter import (
    render_json_report,
    render_terminal_report,
    write_json_report,
)
from devcheck.runner import run_diagnostics

__all__ = [
    "build_default_config",
    "build_parser",
    "main",
]

_EXIT_CODE_EPILOG = """exit codes:
  0  All required checks passed (warning-only reports also exit 0)
  1  One or more diagnostic checks failed
  2  Invalid CLI arguments or configuration error
  3  Unexpected internal application error or report write failure
"""


def build_default_config() -> AppConfig:
    """Construct the built-in default configuration when ``--config`` is omitted."""
    return AppConfig(
        python=PythonConfig(min_version=DEFAULT_MIN_VERSION),
        disk_paths=(DiskCheckTarget(path="."),),
        tools=DEFAULT_TOOLS,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the ``argparse`` parser for the ``devcheck`` CLI."""
    parser = argparse.ArgumentParser(
        prog="devcheck",
        description="Inspect a developer machine and emit deterministic diagnostic reports.",
        epilog=_EXIT_CODE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help="Path to a TOML configuration file.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Print structured JSON report to standard output.",
    )
    parser.add_argument(
        "--output",
        metavar="PATH",
        help="Save the structured JSON report to PATH.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``devcheck`` CLI and return a documented process exit code."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return int(ExitCode.OK)
        if isinstance(code, int):
            return code
        return int(ExitCode.INTERNAL_ERROR)

    try:
        config = load_config(args.config) if args.config is not None else build_default_config()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return int(ExitCode.USAGE_OR_CONFIG_ERROR)
    except Exception as exc:
        print(f"Unexpected internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return int(ExitCode.INTERNAL_ERROR)

    try:
        report = run_diagnostics(config)
        if args.output is not None:
            write_json_report(report, args.output)
        rendered = (
            render_json_report(report) if args.json_output else render_terminal_report(report)
        )
    except ReportWriteError as exc:
        print(f"Report write error: {exc}", file=sys.stderr)
        return int(ExitCode.INTERNAL_ERROR)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return int(ExitCode.USAGE_OR_CONFIG_ERROR)
    except Exception as exc:
        print(f"Unexpected internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return int(ExitCode.INTERNAL_ERROR)

    sys.stdout.write(rendered)
    return int(exit_code_for_report(report))
