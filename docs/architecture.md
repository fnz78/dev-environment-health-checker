# Architecture

This document describes the implemented architecture of `devcheck` (`dev-environment-health-checker` v`0.1.0`).

## High-Level Flow

```mermaid
flowchart LR
    CLI["cli.py (argparse)"] --> CFG["config.py (tomllib)"]
    CFG --> RUN["runner.py (Orchestrator)"]
    RUN --> CHK["checks/*"]
    CHK --> MOD["models.py"]
    MOD --> RUN
    RUN --> REP["reporter.py"]
    RUN --> EXIT["exit_codes.py"]
    EXC["exceptions.py"] -.-> CFG
    EXC -.-> REP
    EXC -.-> CLI
```

1. `cli.py` parses arguments (`--config`, `--json`, `--output`, `--version`, `--help`).
2. `config.py` loads and validates the TOML file via stdlib `tomllib`, or `cli.build_default_config()` constructs defaults when `--config` is omitted.
3. `runner.py` executes configured checks in deterministic order, isolating unexpected errors per check.
4. `models.py` stores immutable results (`DiagnosticResult`), counts (`ReportSummary`), and the complete `DiagnosticReport`.
5. `reporter.py` formats plain-text terminal output or indented JSON (and optionally writes JSON to disk with LF line endings).
6. `exit_codes.py` maps `DiagnosticReport` to an `ExitCode`, and `cli.py` writes diagnostics to `stdout` and errors to `stderr`.

## Module Responsibilities

| Module | Responsibility |
| --- | --- |
| `src/devcheck/__init__.py` | Exports `__version__ = "0.1.0"`. |
| `src/devcheck/__main__.py` | Supports `python -m devcheck` by calling `devcheck.cli.main()`. |
| `src/devcheck/cli.py` | Thin `argparse` interface, default config builder, stream routing, and top-level exception-to-exit-code translation. |
| `src/devcheck/config.py` | Strict TOML loading (`load_config`), in-memory validation (`parse_config_mapping`), and frozen config dataclasses (`AppConfig`, `PythonConfig`, `EnvConfig`, `ConfigFileTarget`, `ExecutableTarget`, `ReportConfig`). |
| `src/devcheck/exceptions.py` | Domain exceptions: `DevCheckError`, `ConfigError`, `ConfigFileNotFoundError`, `ConfigParseError`, `ConfigValidationError`, `ReportError`, and `ReportWriteError`. |
| `src/devcheck/exit_codes.py` | `ExitCode(IntEnum)` (`0`, `1`, `2`, `3`) and `exit_code_for_report()`. |
| `src/devcheck/models.py` | `CheckStatus(StrEnum)` (`pass`, `warning`, `fail`), `DiagnosticResult`, `ReportSummary`, and `DiagnosticReport`. Free of terminal formatting. |
| `src/devcheck/runner.py` | `CheckDependencies` DI container and `run_diagnostics()`. Isolates per-check failures, enforces optional `python.max_version`, and guarantees deterministic execution order. |
| `src/devcheck/reporter.py` | `determine_overall_status()`, `render_terminal_report()`, `render_json_report()`, and `write_json_report()` with recursive secret redaction. |
| `src/devcheck/checks/python_check.py` | `parse_version()` (strict ASCII `MAJOR.MINOR[.MICRO]` or integer sequences) and `check_python_version()`. |
| `src/devcheck/checks/disk_check.py` | `DiskCheckTarget`, `check_disk_space()`, and `check_disk_spaces()` using `shutil.disk_usage` (or injected provider). |
| `src/devcheck/checks/environment_check.py` | `check_environment_variable()` and `check_environment_variables()` with unconditional value redaction and `required` precedence. |
| `src/devcheck/checks/tools_check.py` | `ToolSpec`, `DEFAULT_TOOLS`, `check_tool()`, and `check_tools()` using `shutil.which`, explicit path validation, and safe `subprocess.run(..., shell=False)`. |
| `src/devcheck/checks/config_files.py` | `check_config_file()` validating existence, regular-file status, and optional `toml`/`json` syntax. |
| `src/devcheck/checks/executables.py` | `check_executable_path()` validating existence, regular-file status, and `os.access(..., os.X_OK)`. |

## Deterministic Execution Order

`run_diagnostics()` always runs checks in this canonical order:

1. `python_version`
2. `disk_space:*` (sorted by path)
3. `env:*` (deduplicated with `required` precedence, sorted by variable name)
4. `tool:*` (sorted case-insensitively by tool name)
5. `config_file:*` (sorted by path)
6. `executable:*` (sorted case-insensitively by label)
7. Injected `extra_checks` (sorted by name)

`reporter.py` additionally sorts results by `(name.lower(), name, status.value, message)` and serializes JSON with `sort_keys=True`, `indent=2`, UTF-8 encoding, and LF (`\n`) line endings when writing files.

## Configuration Validation Rules

- Root must be a TOML table containing only known sections: `python`, `disk`, `env`, `tools`, `config_files`, `executables`, `report`.
- `[python]` with `min_version` is required. Optional `max_version` must be greater than or equal to `min_version`.
- Optional sections receive defaults when omitted, but invalid keys or types always raise `ConfigValidationError`.
- Missing config file (`ConfigFileNotFoundError`), malformed TOML/UTF-8 (`ConfigParseError`), and schema/syntax errors (`ConfigValidationError`) are raised as distinct exception types.
- Syntactically valid disk/tool/file paths that do not exist on disk are accepted at config-parse time and evaluated by their checks at runtime.

## Error Handling & Exit Codes

| Exit Code | Enum | Condition |
| --- | --- | --- |
| `0` | `ExitCode.OK` | All checks passed, or warnings occurred with zero failures. |
| `1` | `ExitCode.CHECK_FAILED` | One or more checks returned `fail`. |
| `2` | `ExitCode.USAGE_OR_CONFIG_ERROR` | Invalid CLI flags or any `ConfigError`. |
| `3` | `ExitCode.INTERNAL_ERROR` | `ReportWriteError` or unexpected runtime exception in the CLI. |

Inside `runner.py`, unexpected exceptions from individual checks are caught and converted into `DiagnosticResult(status=CheckStatus.FAIL, details={"unexpected": True, ...})` so remaining independent checks still run. For `env:*` checks, unexpected exception text is redacted (`redacted: True`, `error_type` only).

## Security & Privacy Design

- Zero network libraries or outbound requests.
- Zero collection of usernames, hostnames, or unrelated environment variables.
- Environment variable values are never placed in `DiagnosticResult` messages or details.
- `reporter.py` applies recursive defense-in-depth redaction for sensitive key names (`secret`, `password`, `passwd`, `token`, `api_key`, `apikey`, `access_key`, `private_key`, `credential`, `auth`, plus exact `value`/`val`/`raw`/`env_value` on `env:*` checks) and inline `key=value` assignments.
- All subprocess calls use `shell=False`, explicit positive finite timeouts, `stdin=subprocess.DEVNULL`, and `encoding="utf-8", errors="replace"`.

## Known Limitations

- `[report]` options (`format`, `include_timestamp`, `strict`) and `env.secret_names` are validated by `config.py`, but the CLI currently does not consume `[report]` settings, does not add timestamps, and `environment_check.py` redacts all inspected env vars unconditionally.
- Tool checks report version strings without evaluating minimum tool version constraints.
- `--config` must be supplied explicitly; local `devcheck.toml` files are not auto-discovered.
- On Windows, `os.access(..., os.X_OK)` provides basic existence/permission checks rather than deep executable verification.
