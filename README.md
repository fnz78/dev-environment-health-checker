# Developer Environment Health Checker (`devcheck`)

A lightweight, deterministic command-line diagnostic tool that inspects a developer's machine and emits structured human-readable terminal reports and JSON reports with zero runtime dependencies.

It helps teams quickly catch missing tools, unsupported Python versions, low disk space, missing or empty environment variables (without exposing secret values), and broken configuration files across Windows, Linux, and macOS.

## Features

- **Python runtime check:** Validates the active interpreter against configured `min_version` (and optional `max_version`).
- **Disk space check:** Reports total, used, and free space (bytes and GiB) at configurable paths against minimum free-space thresholds.
- **Environment variable check:** Checks required and optional variables, distinguishing missing vs. empty/whitespace values while never exposing secret values.
- **Developer tool detection:** Detects Git, Docker, Node.js, npm, and custom configured tools via `shutil.which` or explicit `executable_path` overrides, retrieving versions safely with `shell=False` and timeouts.
- **Config file & executable validation:** Verifies existence, regular-file status, optional TOML/JSON syntax, and executability of configured paths.
- **Deterministic reports:** Emits sorted plain-text terminal output or indented JSON (LF line endings for cross-platform consistency).
- **CI-friendly exit codes:** Distinguishes pass/warning-only, check failures, CLI/config errors, and internal/write errors.
- **Pure standard library runtime:** Zero third-party runtime dependencies.

## System Requirements

- **Python:** 3.11 or newer (`3.11`, `3.12`, `3.13`, and `3.14` listed in package metadata).
- **Operating systems:** Windows, Linux, and macOS.

## Installation

### Virtual Environment & Editable Install (Development)

```bash
python -m venv .venv
```

Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Linux / macOS:

```bash
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

### Install from a Built Wheel

After building distributions (see [Packaging](#packaging)), install the wheel into any virtual environment:

```bash
python -m pip install dist/dev_environment_health_checker-0.1.0-py3-none-any.whl
```

### Install from PyPI (Once Published)

This package is not published to PyPI yet. Once published:

```bash
python -m pip install dev-environment-health-checker
```

## Quick Start

```bash
devcheck
devcheck --json
devcheck --config examples/devcheck.example.toml
devcheck --json --output report.json
```

You can also run the package as a module: `python -m devcheck`.

## CLI Commands

| Command | Description |
| --- | --- |
| `devcheck` | Run default diagnostics and print a terminal report to `stdout`. |
| `devcheck --json` | Print pure, valid JSON to `stdout` (no extra terminal decorations). |
| `devcheck --config PATH` | Load and strictly validate a TOML configuration file at `PATH`. |
| `devcheck --output PATH` | Save the JSON report to `PATH` and print the terminal report to `stdout`. |
| `devcheck --json --output PATH` | Save the JSON report to `PATH` and print JSON to `stdout`. |
| `devcheck --version` | Display the installed package version (`devcheck 0.1.0`). |
| `devcheck --help` | Show CLI usage, options, and exit codes. |

When `--config` is omitted, `devcheck` uses built-in defaults: Python `>=3.11.0`, current directory (`.`) with `2.0` GiB free space, and default tool checks (`git` required; `docker`, `node`, `npm` optional).

## Configuration

Configuration files use TOML (parsed via stdlib `tomllib`). See [`examples/devcheck.example.toml`](examples/devcheck.example.toml) for a complete template.

- **`[python]` (required):** `min_version` (required, e.g. `"3.11.0"` or `"3.11"`), optional `max_version`.
- **`[disk]` (optional):** `[[disk.paths]]` entries with `path` (non-empty string) and optional `min_free_gb` (default `2.0`).
- **`[env]` (optional):** `required` and `optional` lists of variable names, plus optional `secret_names`.
- **`[[tools]]` (optional):** Array of tables with `name`, `command`, optional `version_args` (default `["--version"]`), `required` (default `false`), `executable_path`, and `timeout_seconds` (default `5.0`).
- **`[config_files]` (optional):** `[[config_files.files]]` entries with `path`, optional `format` (`"toml"` or `"json"`), and `required` (default `true`).
- **`[executables]` (optional):** `[[executables.paths]]` entries with `name`, `path`, and `required` (default `true`).
- **`[report]` (optional):** `format` (`"terminal"` or `"json"`), `include_timestamp` (`bool`), and `strict` (`bool`).

Missing optional sections use defaults, while missing required sections, unknown keys, or invalid values always raise a configuration error (exit code `2`) rather than silently falling back. Syntactically valid paths that do not exist on disk are accepted during config parsing and reported as failed/warning checks at runtime.

## Sample Terminal Output

```text
Developer Environment Health Report
===================================
[PASS]    disk_space:.: Disk space at '.': 192.36 GiB free (used 2.95 GiB / total 195.31 GiB; minimum 2.00 GiB).
[PASS]    env:PATH: Required environment variable 'PATH' is set (value redacted).
[PASS]    python_version: Python 3.14.0 meets minimum required version 3.11.0.
[WARNING] tool:docker: Optional tool 'docker' ('docker') is not installed or not on PATH.
[PASS]    tool:git: Tool 'git' is installed (git version 2.47.0) at '/usr/bin/git'.
[PASS]    tool:node: Tool 'node' is installed (v22.5.0) at '/usr/local/bin/node'.
[PASS]    tool:npm: Tool 'npm' is installed (10.8.2) at '/usr/local/bin/npm'.

Summary
-------
Total: 7 | Passed: 6 | Warnings: 1 | Failed: 0
Overall Status: WARNING
```

## JSON Report Example

```json
{
  "overall_status": "warning",
  "results": [
    {
      "details": {
        "detected_version": "3.14.0",
        "min_version": "3.11.0",
        "supported": true
      },
      "message": "Python 3.14.0 meets minimum required version 3.11.0.",
      "name": "python_version",
      "status": "pass"
    },
    {
      "details": {
        "command": "docker",
        "executable_path": null,
        "installed": false,
        "required": false,
        "tool": "docker",
        "version": null
      },
      "message": "Optional tool 'docker' ('docker') is not installed or not on PATH.",
      "name": "tool:docker",
      "status": "warning"
    }
  ],
  "summary": {
    "failed": 0,
    "passed": 1,
    "total": 2,
    "warnings": 1
  }
}
```

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | All required checks passed. Warning-only reports also exit `0`. |
| `1` | One or more diagnostic checks failed. |
| `2` | Invalid CLI arguments or configuration error (missing file, malformed TOML, or schema violation). |
| `3` | Unexpected internal application error or report file write failure. |

Diagnostic reports are written to `stdout`; all configuration, CLI, write, and unexpected errors are written to `stderr`.

## Running Tests

```bash
pytest -v
pytest --cov=devcheck --cov-report=term-missing
ruff check .
ruff format --check .
```

See [`docs/testing.md`](docs/testing.md) for test categories, mocking patterns, security checks, and CI details.

## Packaging

With `build` installed (included in the `dev` extra):

```bash
python -m build
```

This builds both the wheel (`.whl`) and source distribution (`.tar.gz`) under `dist/` using `setuptools` and `pyproject.toml`.

## Supported Operating Systems

- Windows
- Linux
- macOS

Paths expand `~` and environment variables, subprocesses decode UTF-8 with `errors="replace"`, and JSON report files always write LF (`\n`) line endings.

## Security & Privacy

- Read-only local inspection with zero network calls or uploads.
- Environment variable values are never recorded, printed, or serialized (`redacted: true` metadata only), and the reporter applies recursive defense-in-depth redaction for sensitive key names and inline `key=value` secret assignments.
- Subprocesses always run with `shell=False`, explicit timeouts, and `stdin=subprocess.DEVNULL`.
- No user identity or unnecessary personal information is collected.

## Known Limitations

- The `[report]` section (`format`, `include_timestamp`, `strict`) is parsed and validated by `config.py`, but the CLI currently controls output format and saving via `--json` and `--output` only, does not enforce a `--strict` warning-as-failure mode, and does not embed timestamps in reports.
- `env.secret_names` is validated in `config.py`, while `environment_check.py` unconditionally redacts every inspected environment variable value.
- Tool checks report detected version strings but do not compare them against a minimum tool version constraint.
- `devcheck` does not auto-discover a local `devcheck.toml`; pass `--config PATH` explicitly to use a config file.
- On Windows, `os.access(path, os.X_OK)` provides basic existence/permission checking rather than full executable header/ACL validation.
- The package is not yet published to PyPI.

## Documentation & Contributing

- Architecture and module responsibilities: [`docs/architecture.md`](docs/architecture.md)
- Testing strategy and CI: [`docs/testing.md`](docs/testing.md)

To contribute, create a branch, keep changes typed and focused, add unit/integration tests for new behavior, ensure `ruff check .`, `ruff format --check .`, and `pytest --cov=devcheck` pass, and open a pull request.

## License

MIT License — see [`LICENSE`](LICENSE).
