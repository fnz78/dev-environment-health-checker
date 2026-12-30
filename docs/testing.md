# Testing Guide

This document describes the automated test suite, quality checks, and CI workflow for `devcheck`.

## Running Tests & Quality Checks

Activate your virtual environment (with `.[dev]` installed), then run:

```bash
# Run all tests with verbose output
pytest -v

# Run tests with branch coverage report
pytest --cov=devcheck --cov-report=term-missing

# Static linting
ruff check .

# Formatting verification
ruff format --check .

# Auto-format code
ruff format .
```

## Test Suite Layout

### Unit Tests (`tests/unit/`)

| File | Scope |
| --- | --- |
| `test_models.py` | `CheckStatus`, `DiagnosticResult`, `ReportSummary`, and `DiagnosticReport` creation, validation, immutability, defensive copying, and deterministic JSON output. |
| `test_python_check.py` | Supported/unsupported Python versions, major/minor/micro boundaries, `monkeypatch` of `sys.version_info`, injected providers, malformed inputs, provider exceptions, and no stdout/stderr output. |
| `test_disk_check.py` | Sufficient/insufficient space, exact boundary, nonexistent path, `PermissionError`, generic `OSError`, invalid path/threshold configs, malformed usage objects, multi-path sorting, and Unicode/spaces in paths. |
| `test_environment_check.py` | Required/optional variable presence, missing vs. empty/whitespace values, deduplication with `required` precedence, secret redaction in JSON, and invalid variable names. |
| `test_tools_check.py` | Installed/missing required & optional tools, stderr version fallback, empty `version_args`, explicit `executable_path` checks (valid, missing, directory, non-executable, `OSError`), non-zero exits, timeouts, `shell=False`, and invalid `ToolSpec`. |
| `test_config_files.py` | Existence-only, valid/invalid TOML & JSON, missing required/optional, directory target, unsupported format, `PermissionError`, and Unicode/spaces in paths. |
| `test_executables.py` | Executable checks, missing required/optional, directory target, non-executable file, `PermissionError`, and Unicode/spaces in paths. |
| `test_config.py` | Valid full and minimal TOML configs, validating `examples/devcheck.example.toml`, empty config file, missing file vs. malformed TOML vs. invalid UTF-8, invalid schema/types/thresholds/paths/versions/tools, and Unicode/spaces in paths. |
| `test_reporter.py` | Healthy/warning/failed/empty reports, determinism across input order, JSON validity and indentation, sensitive-value redaction, LF line endings on disk, and write errors (directory, missing parent, `PermissionError`, generic `OSError`). |
| `test_security.py` | AST static checks (no network/identity imports, no `shell=True`, no `print()` outside `cli.py`), shell-injection payload handling with `shell=False`, non-dumping of unrelated env vars, and nested list/tuple secret redaction. |

### Integration Tests (`tests/integration/`)

| File | Scope |
| --- | --- |
| `test_runner_integration.py` | Full config-to-report execution: all checks passing and deterministic, one missing dependency, multiple failed checks, `python.max_version` enforcement, config errors, and isolated unexpected failures (including redacted env exceptions). |
| `test_cli.py` | Exit-code policy, in-process CLI stream/error routing (`--json`, `--config`, `--output`, `--json --output`, warning-only `0`, failure `1`, config/arg error `2`, write/internal error `3`), and `subprocess.run` invocations of `python -m devcheck` including Unicode and spaces in paths. |

## Isolation Principles

- Unit tests mock or inject `sys.version_info`, `shutil.disk_usage`, `os.environ`, `shutil.which`, `os.access`, and `subprocess.run`—they never require Docker, Node.js, or Git to be installed and never mutate the host environment.
- Filesystem tests use pytest's `tmp_path` fixture exclusively.
- Security tests verify both static AST invariants and runtime behavior.

## Packaging & Distribution Verification

To verify wheel and source distribution builds locally:

```bash
python -m build
```

Artifacts are written to `dist/`.

## Continuous Integration

[`.github/workflows/tests.yml`](../.github/workflows/tests.yml) runs on every `push` and `pull_request`:

- **`lint` job (`ubuntu-latest`, Python `3.12`):** Runs `ruff check .` and `ruff format --check .`.
- **`test` matrix job (`fail-fast: false`):** Runs `pytest -v --cov=devcheck --cov-report=term-missing --cov-report=xml` across `ubuntu-latest`, `windows-latest`, and `macos-latest` on Python `3.11`, `3.12`, `3.13`, and `3.14`. Uploads `coverage.xml` from `ubuntu-latest` / Python `3.12`.

## Latest Verified Local Run

On Windows (Python `3.14.0`):

- `pytest --cov=devcheck --cov-report=term-missing -q`: **240 passed, 0 failed, 0 skipped** in `2.30s`, **99%** overall coverage (`1025` statements, `9` missed; `298` branches, `5` partial).
- `src/devcheck/__main__.py` reports `0%` in-process because `pytest-cov` does not trace child subprocesses launched via `python -m devcheck`.
- `ruff check .`: `All checks passed!`
- `ruff format --check .`: `33 files already formatted`.

## Contribution Checklist

1. Add or update unit/integration tests for every behavioral change without weakening existing assertions.
2. Avoid relying on host-installed tools or real disk/env state in tests.
3. Run `ruff format .`, `ruff check .`, and `pytest --cov=devcheck --cov-report=term-missing` before opening a pull request.
