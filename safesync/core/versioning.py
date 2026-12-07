"""Snapshot discovery, temporary-folder cleanup, and retention."""

from __future__ import annotations

import logging
import re
import shutil
import time
from pathlib import Path

SNAPSHOT_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:_\d+)?$")
STALE_TEMP_AGE_SECONDS = 24 * 60 * 60


def list_snapshots(destination: Path) -> list[Path]:
    """Return complete snapshot directories in chronological order."""
    if not destination.is_dir():
        return []
    snapshots = [
        path
        for path in destination.iterdir()
        if path.is_dir()
        and SNAPSHOT_PATTERN.fullmatch(path.name)
        and (path / "manifest.json").is_file()
        and ((path / "files").is_dir() or (path / "snapshot.zip").is_file())
    ]
    return sorted(snapshots, key=lambda path: (path.name[:19], _snapshot_suffix(path.name)))


def _snapshot_suffix(name: str) -> int:
    """Return a numeric collision suffix for deterministic same-second ordering."""
    return int(name[20:]) if len(name) > 19 else 0


def cleanup_stale_temporary_snapshots(
    destination: Path,
    *,
    older_than_seconds: int = STALE_TEMP_AGE_SECONDS,
    now: float | None = None,
) -> list[Path]:
    """Remove old incomplete `.tmp_` snapshot directories from a destination."""
    if not destination.is_dir():
        return []
    current_time = time.time() if now is None else now
    removed: list[Path] = []
    for path in destination.iterdir():
        if (
            path.is_dir()
            and path.name.startswith(".tmp_")
            and current_time - path.stat().st_mtime >= older_than_seconds
        ):
            shutil.rmtree(path)
            removed.append(path)
    return removed


def prune_snapshots(
    destination: Path,
    retention_count: int,
    *,
    logger: logging.Logger | None = None,
) -> list[Path]:
    """Keep the newest successful snapshot and prune older snapshots to the limit."""
    if retention_count < 1:
        raise ValueError("retention_count must be at least 1.")
    log = logger or logging.getLogger(__name__)
    snapshots = list_snapshots(destination)
    removed: list[Path] = []
    for snapshot in snapshots[: max(0, len(snapshots) - retention_count)]:
        try:
            shutil.rmtree(snapshot)
            removed.append(snapshot)
        except OSError:
            log.exception("Could not prune old snapshot %s", snapshot)
            raise
    return removed
