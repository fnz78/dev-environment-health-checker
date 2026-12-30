"""Unit tests for :mod:`devcheck.checks.disk_check`."""

from __future__ import annotations

import json
import shutil
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest

from devcheck.checks.disk_check import (
    DiskCheckTarget,
    check_disk_space,
    check_disk_spaces,
)
from devcheck.models import CheckStatus

pytestmark = pytest.mark.unit

Usage = namedtuple("Usage", ["total", "used", "free"])
GIB = 1024**3


class TestDiskSpaceOutcomes:
    """Tests for sufficient, insufficient, and boundary disk space checks."""

    def test_sufficient_disk_space_passes_and_reports_sizes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            shutil,
            "disk_usage",
            lambda _path: Usage(total=100 * GIB, used=40 * GIB, free=60 * GIB),
        )

        result = check_disk_space("/workspace", min_free_gb=10.0)

        assert result.name == "disk_space:/workspace"
        assert result.status is CheckStatus.PASS
        assert result.details == {
            "path": "/workspace",
            "total_bytes": 100 * GIB,
            "used_bytes": 40 * GIB,
            "free_bytes": 60 * GIB,
            "total_gb": 100.0,
            "used_gb": 40.0,
            "free_gb": 60.0,
            "min_free_gb": 10.0,
            "sufficient": True,
        }
        assert "60.00 GiB free" in result.message
        assert "40.00 GiB" in result.message
        assert "100.00 GiB" in result.message

    def test_insufficient_disk_space_fails(self) -> None:
        result = check_disk_space(
            "/data",
            min_free_gb=5.0,
            disk_usage_provider=lambda _p: Usage(total=50 * GIB, used=48 * GIB, free=2 * GIB),
        )

        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert result.details["sufficient"] is False
        assert result.details["free_gb"] == 2.0
        assert result.details["min_free_gb"] == 5.0
        assert "Insufficient disk space" in result.message

    def test_exact_threshold_boundary_passes(self) -> None:
        result = check_disk_space(
            ".",
            min_free_gb=2.0,
            disk_usage_provider=lambda _p: Usage(total=20 * GIB, used=18 * GIB, free=2 * GIB),
        )

        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["sufficient"] is True

    def test_no_direct_terminal_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        check_disk_space(
            ".",
            min_free_gb=1.0,
            disk_usage_provider=lambda _p: Usage(total=10 * GIB, used=2 * GIB, free=8 * GIB),
        )
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestDiskSpaceErrors:
    """Tests for nonexistent paths, permission errors, and invalid configs."""

    def test_nonexistent_path_returns_fail_result(self) -> None:
        def missing_path(_p: Path) -> Usage:
            raise FileNotFoundError("No such file or directory")

        result = check_disk_space("/does/not/exist", disk_usage_provider=missing_path)

        assert result.status is CheckStatus.FAIL
        assert "does not exist" in result.message
        assert result.details is not None
        assert result.details["error"].startswith("FileNotFoundError:")
        assert json.loads(result.to_json())["status"] == "fail"

    def test_permission_error_returns_fail_result(self) -> None:
        def denied_path(_p: Path) -> Usage:
            raise PermissionError("Access is denied")

        result = check_disk_space("Z:\\restricted", disk_usage_provider=denied_path)

        assert result.status is CheckStatus.FAIL
        assert "Permission denied" in result.message
        assert result.details is not None
        assert result.details["error"].startswith("PermissionError:")

    def test_generic_os_error_returns_fail_result(self) -> None:
        def broken_drive(_p: Path) -> Usage:
            raise OSError("Device not ready")

        result = check_disk_space("E:\\", disk_usage_provider=broken_drive)

        assert result.status is CheckStatus.FAIL
        assert "Unable to inspect disk space" in result.message
        assert result.details is not None
        assert result.details["error"].startswith("OSError:")

    @pytest.mark.parametrize(
        "bad_path",
        ["", "   ", "bad\x00path", None, 123],
    )
    def test_invalid_configuration_path_returns_fail_result(self, bad_path: Any) -> None:
        result = check_disk_space(
            bad_path,
            disk_usage_provider=lambda _p: Usage(total=10 * GIB, used=1 * GIB, free=9 * GIB),
        )

        assert result.name == "disk_space:<invalid>"
        assert result.status is CheckStatus.FAIL
        assert "Invalid disk check path configuration" in result.message
        assert json.loads(result.to_json())["status"] == "fail"

    @pytest.mark.parametrize("bad_threshold", [-1.0, float("nan"), float("inf"), True, "2"])
    def test_invalid_threshold_returns_fail_result(self, bad_threshold: Any) -> None:
        result = check_disk_space(
            ".",
            min_free_gb=bad_threshold,
            disk_usage_provider=lambda _p: Usage(total=10 * GIB, used=1 * GIB, free=9 * GIB),
        )

        assert result.status is CheckStatus.FAIL
        assert "Invalid disk threshold configuration" in result.message

    def test_malformed_usage_object_returns_fail_result(self) -> None:
        result = check_disk_space(".", disk_usage_provider=lambda _p: object())
        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert "total, used, and free" in result.details["error"]

    def test_negative_usage_value_returns_fail_result(self) -> None:
        result = check_disk_space(
            ".",
            disk_usage_provider=lambda _p: Usage(total=10, used=-1, free=11),
        )
        assert result.status is CheckStatus.FAIL
        assert result.details is not None
        assert "non-negative integer" in result.details["error"]


class TestMultiplePathsAndCrossPlatform:
    """Tests for multiple configured paths and OS path styles."""

    def test_multiple_configured_paths_sorted_deterministically(self) -> None:
        usage_map = {
            str(Path("/z-drive")): Usage(total=100 * GIB, used=95 * GIB, free=5 * GIB),
            str(Path("C:\\projects")): Usage(total=200 * GIB, used=100 * GIB, free=100 * GIB),
            str(Path("/Users/dev")): Usage(total=120 * GIB, used=50 * GIB, free=70 * GIB),
        }

        targets = [
            DiskCheckTarget(path="/z-drive", min_free_gb=10.0),
            DiskCheckTarget(path="C:\\projects", min_free_gb=10.0),
            DiskCheckTarget(path="/Users/dev", min_free_gb=10.0),
        ]

        results = check_disk_spaces(targets, disk_usage_provider=lambda p: usage_map[str(p)])

        assert [r.name for r in results] == sorted(r.name for r in results)
        by_name = {r.name: r for r in results}
        assert by_name["disk_space:/Users/dev"].status is CheckStatus.PASS
        assert by_name["disk_space:/z-drive"].status is CheckStatus.FAIL
        assert by_name["disk_space:C:\\projects"].status is CheckStatus.PASS

    def test_unicode_and_spaces_in_disk_path(self) -> None:
        path = "C:\\Users\\Jöhn Doe\\My Projects\\資料"
        result = check_disk_space(
            path,
            min_free_gb=1.0,
            disk_usage_provider=lambda _p: Usage(total=10 * GIB, used=2 * GIB, free=8 * GIB),
        )
        assert result.status is CheckStatus.PASS
        assert result.details is not None
        assert result.details["path"] == path
