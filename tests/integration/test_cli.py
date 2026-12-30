"""Integration tests for the ``devcheck`` CLI and console entry point."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from devcheck import __version__, cli
from devcheck.exit_codes import ExitCode, exit_code_for_report
from devcheck.models import CheckStatus, DiagnosticReport, DiagnosticResult

pytestmark = pytest.mark.integration


def _make_report(statuses: list[CheckStatus]) -> DiagnosticReport:
    return DiagnosticReport.from_results(
        [
            DiagnosticResult(
                name=f"check_{index}",
                status=status,
                message=f"status is {status.value}",
            )
            for index, status in enumerate(statuses)
        ]
    )


class TestExitCodePolicy:
    """Tests for documented exit-code mapping."""

    def test_pass_only_returns_zero(self) -> None:
        report = _make_report([CheckStatus.PASS, CheckStatus.PASS])
        assert exit_code_for_report(report) is ExitCode.OK

    def test_warning_only_returns_zero(self) -> None:
        report = _make_report([CheckStatus.PASS, CheckStatus.WARNING])
        assert exit_code_for_report(report) is ExitCode.OK

    def test_any_failure_returns_one(self) -> None:
        report = _make_report([CheckStatus.PASS, CheckStatus.WARNING, CheckStatus.FAIL])
        assert exit_code_for_report(report) is ExitCode.CHECK_FAILED


class TestCliInProcess:
    """Fast CLI tests exercising routing, error handling, and output streams."""

    def test_default_terminal_output_exits_zero(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(cli, "run_diagnostics", lambda _cfg: _make_report([CheckStatus.PASS]))

        code = cli.main([])
        captured = capsys.readouterr()

        assert code == 0
        assert "Developer Environment Health Report" in captured.out
        assert "Overall Status: PASS" in captured.out
        assert captured.err == ""

    def test_warning_only_report_exits_zero(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            cli, "run_diagnostics", lambda _cfg: _make_report([CheckStatus.WARNING])
        )

        code = cli.main([])
        captured = capsys.readouterr()

        assert code == 0
        assert "Overall Status: WARNING" in captured.out
        assert captured.err == ""

    def test_failed_report_exits_one(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(cli, "run_diagnostics", lambda _cfg: _make_report([CheckStatus.FAIL]))

        code = cli.main([])
        captured = capsys.readouterr()

        assert code == 1
        assert "Overall Status: FAIL" in captured.out
        assert captured.err == ""

    def test_json_mode_emits_pure_valid_json(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(cli, "run_diagnostics", lambda _cfg: _make_report([CheckStatus.PASS]))

        code = cli.main(["--json"])
        captured = capsys.readouterr()

        assert code == 0
        assert captured.err == ""
        parsed = json.loads(captured.out)
        assert parsed["overall_status"] == "pass"
        assert parsed["summary"] == {"total": 1, "passed": 1, "warnings": 0, "failed": 0}

    def test_output_flag_writes_json_and_prints_terminal(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(cli, "run_diagnostics", lambda _cfg: _make_report([CheckStatus.PASS]))
        report_file = tmp_path / "report.json"

        code = cli.main(["--output", str(report_file)])
        captured = capsys.readouterr()

        assert code == 0
        assert "Developer Environment Health Report" in captured.out
        assert captured.err == ""
        saved = json.loads(report_file.read_text(encoding="utf-8"))
        assert saved["overall_status"] == "pass"

    def test_json_and_output_flags_together(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            cli,
            "run_diagnostics",
            lambda _cfg: _make_report([CheckStatus.PASS, CheckStatus.WARNING]),
        )
        report_file = tmp_path / "report.json"

        code = cli.main(["--json", "--output", str(report_file)])
        captured = capsys.readouterr()

        assert code == 0
        assert captured.err == ""
        stdout_data = json.loads(captured.out)
        file_data = json.loads(report_file.read_text(encoding="utf-8"))
        assert stdout_data == file_data
        assert stdout_data["overall_status"] == "warning"

    def test_config_flag_loads_specified_file(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg_file = tmp_path / "custom.toml"
        cfg_file.write_text('[python]\nmin_version = "3.11.0"\n', encoding="utf-8")
        seen_source: list[Path | None] = []

        def fake_runner(cfg: cli.AppConfig) -> DiagnosticReport:
            seen_source.append(cfg.source_path)
            return _make_report([CheckStatus.PASS])

        monkeypatch.setattr(cli, "run_diagnostics", fake_runner)

        code = cli.main(["--config", str(cfg_file), "--json"])
        captured = capsys.readouterr()

        assert code == 0
        assert seen_source == [cfg_file]
        assert json.loads(captured.out)["overall_status"] == "pass"

    def test_missing_config_exits_two_with_stderr(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        code = cli.main(["--config", str(tmp_path / "missing.toml")])
        captured = capsys.readouterr()

        assert code == 2
        assert captured.out == ""
        assert "Configuration error" in captured.err

    def test_malformed_config_exits_two_with_stderr(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        bad = tmp_path / "bad.toml"
        bad.write_text("[python\nmin_version = '3.11'\n", encoding="utf-8")

        code = cli.main(["--config", str(bad)])
        captured = capsys.readouterr()

        assert code == 2
        assert captured.out == ""
        assert "Configuration error" in captured.err

    def test_output_write_error_exits_three_with_stderr(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(cli, "run_diagnostics", lambda _cfg: _make_report([CheckStatus.PASS]))

        # Passing an existing directory as output path triggers ReportWriteError.
        code = cli.main(["--json", "--output", str(tmp_path)])
        captured = capsys.readouterr()

        assert code == 3
        assert captured.out == ""
        assert "Report write error" in captured.err

    def test_unexpected_internal_error_exits_three_with_stderr(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def exploding_runner(_cfg: cli.AppConfig) -> DiagnosticReport:
            raise RuntimeError("boom")

        monkeypatch.setattr(cli, "run_diagnostics", exploding_runner)

        code = cli.main(["--json"])
        captured = capsys.readouterr()

        assert code == 3
        assert captured.out == ""
        assert "Unexpected internal error" in captured.err
        assert "boom" in captured.err

    def test_invalid_arguments_exits_two_with_stderr(
        self,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        code = cli.main(["--definitely-not-a-flag"])
        captured = capsys.readouterr()

        assert code == 2
        assert captured.out == ""
        assert "unrecognized arguments" in captured.err


class TestCliSubprocess:
    """Subprocess tests verifying the packaged console script and ``python -m devcheck``."""

    def test_version_flag(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "devcheck", "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        assert proc.returncode == 0
        assert proc.stdout.strip() == f"devcheck {__version__}"
        assert proc.stderr == ""

    def test_help_flag(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "devcheck", "--help"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        assert proc.returncode == 0
        assert "--config" in proc.stdout
        assert "--json" in proc.stdout
        assert "--output" in proc.stdout
        assert "exit codes:" in proc.stdout

    def test_subprocess_json_and_output_with_config(self, tmp_path: Path) -> None:
        cfg_file = tmp_path / "devcheck.toml"
        cfg_file.write_text(
            """
tools = []

[python]
min_version = "3.11.0"

[disk]
[[disk.paths]]
path = "."
min_free_gb = 0.0

[env]
required = ["PATH"]
optional = []
""",
            encoding="utf-8",
        )
        out_file = tmp_path / "out.json"

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "devcheck",
                "--config",
                str(cfg_file),
                "--json",
                "--output",
                str(out_file),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )

        assert proc.returncode == 0
        assert proc.stderr == ""
        stdout_json = json.loads(proc.stdout)
        file_json = json.loads(out_file.read_text(encoding="utf-8"))
        assert stdout_json == file_json
        assert stdout_json["overall_status"] == "pass"

    def test_subprocess_invalid_argument_exits_two(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "devcheck", "--unknown-option"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        assert proc.returncode == 2
        assert proc.stdout == ""
        assert proc.stderr != ""

    def test_unexpected_error_loading_config_exits_three(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def exploding_load(_path: str) -> cli.AppConfig:
            raise RuntimeError("disk controller reset")

        monkeypatch.setattr(cli, "load_config", exploding_load)

        code = cli.main(["--config", str(tmp_path / "cfg.toml")])
        captured = capsys.readouterr()

        assert code == 3
        assert captured.out == ""
        assert "Unexpected internal error" in captured.err

    def test_subprocess_unicode_and_spaces_in_paths(self, tmp_path: Path) -> None:
        folder = tmp_path / "my workspace" / "café_テスト"
        folder.mkdir(parents=True)
        cfg_file = folder / "dev check.toml"
        cfg_file.write_text(
            'tools = []\n\n[python]\nmin_version = "3.11.0"\n',
            encoding="utf-8",
        )
        out_file = folder / "health report.json"

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "devcheck",
                "--config",
                str(cfg_file),
                "--json",
                "--output",
                str(out_file),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=15,
        )

        assert proc.returncode == 0
        assert proc.stderr == ""
        assert json.loads(proc.stdout) == json.loads(out_file.read_text(encoding="utf-8"))
