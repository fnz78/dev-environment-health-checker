# Developer Environment Health Checker (`devcheck`)

A professional, deterministic command-line diagnostic tool that inspects a developer's machine and produces structured human-readable terminal reports and JSON reports.

> **Status:** Core diagnostic checks, configuration validation, runner, reporters, and CLI are implemented.

## Usage

```bash
devcheck                              # Run default diagnostics (terminal output)
devcheck --json                       # Print structured JSON report to stdout
devcheck --config config/devcheck.toml # Use a specified TOML configuration file
devcheck --output report.json         # Save JSON report and print terminal summary
devcheck --json --output report.json  # Print JSON to stdout and save report.json
devcheck --version                    # Display installed package version
devcheck --help                       # Display CLI help and exit codes
```

You can also invoke the package via `python -m devcheck`.

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | All required checks passed (warning-only reports also exit `0`). |
| `1` | One or more diagnostic checks failed. |
| `2` | Invalid CLI arguments or configuration error (missing file, malformed TOML, or schema error). |
| `3` | Unexpected internal application error or report file write failure. |

**Warning policy:** Optional checks (such as Docker, Node.js, npm, or optional environment variables) emit `warning` when missing and do **not** cause a non-zero exit code unless a required check fails.

## Planned Capabilities

- Inspect the installed Python version against configured constraints.
- Check available disk space at configurable paths.
- Verify required environment variables without ever exposing their secret values.
- Detect configured developer tools (such as Git, Docker, Node.js, and npm).
- Validate configuration files and configured executable paths.
- Emit deterministic terminal and JSON reports with meaningful exit codes.
- Cross-platform support across Windows, Linux, and macOS.

## Requirements

- Python 3.11 or newer (uses the standard library `tomllib` with zero runtime dependencies).

## Editable Installation

Create and activate a virtual environment, then install the package in editable mode with development dependencies:

```bash
python -m venv .venv
```

On Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

On Linux / macOS:

```bash
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## Configuration

Copy [`examples/devcheck.example.toml`](examples/devcheck.example.toml) to `devcheck.toml` and customize the checks for your environment.

## Development Tooling

```bash
pytest
pytest --cov=devcheck
ruff check .
ruff format --check .
python -m build
```

## License

MIT License — see [`LICENSE`](LICENSE).
