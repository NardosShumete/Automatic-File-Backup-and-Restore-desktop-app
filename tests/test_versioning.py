"""Tests for snapshot retention and temporary cleanup."""

import time
from pathlib import Path

import pytest

from safesync.core.versioning import cleanup_stale_temporary_snapshots, prune_snapshots


def _make_snapshot(destination: Path, name: str) -> Path:
    snapshot = destination / name
    (snapshot / "files").mkdir(parents=True)
    (snapshot / "manifest.json").write_text("{}", encoding="utf-8")
    return snapshot


def test_retention_keeps_latest_successful_snapshot(tmp_path: Path) -> None:
    """Pruning removes older completed snapshots but leaves the newest."""
    destination = tmp_path / "backups"
    destination.mkdir()
    old = _make_snapshot(destination, "2026-01-01_00-00-00")
    latest = _make_snapshot(destination, "2026-01-02_00-00-00")

    removed = prune_snapshots(destination, retention_count=1)

    assert removed == [old]
    assert latest.is_dir()


def test_retention_orders_same_second_snapshots_numerically(tmp_path: Path) -> None:
    """Collision suffixes sort numerically so retention keeps the latest run."""
    destination = tmp_path / "backups"
    destination.mkdir()
    _make_snapshot(destination, "2026-01-02_00-00-00_2")
    latest = _make_snapshot(destination, "2026-01-02_00-00-00_10")

    removed = prune_snapshots(destination, retention_count=1)

    assert len(removed) == 1
    assert latest.is_dir()


def test_retention_requires_at_least_one_snapshot(tmp_path: Path) -> None:
    """Retention cannot be configured to remove every successful snapshot."""
    with pytest.raises(ValueError):
        prune_snapshots(tmp_path, retention_count=0)


def test_stale_temporary_cleanup_leaves_recent_work_alone(tmp_path: Path) -> None:
    """Only old temporary directories are cleaned up."""
    old_temp = tmp_path / ".tmp_old"
    recent_temp = tmp_path / ".tmp_recent"
    old_temp.mkdir()
    recent_temp.mkdir()
    now = time.time()
    import os

    os.utime(old_temp, (now - 1000, now - 1000))
    os.utime(recent_temp, (now, now))

    removed = cleanup_stale_temporary_snapshots(
        tmp_path, older_than_seconds=100, now=now
    )

    assert removed == [old_temp]
    assert recent_temp.is_dir()
