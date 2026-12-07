"""Tests for SQLite job and snapshot persistence."""

from pathlib import Path

import pytest

from safesync.data.database import Database, FileIndexEntry


def test_job_crud_and_snapshot_history(database: Database, tmp_path: Path) -> None:
    """Job settings, snapshot history, file indexes, and logs persist together."""
    source = tmp_path / "source"
    destination = tmp_path / "backups"
    job = database.add_job(
        "Documents",
        [source],
        destination,
        schedule_type="daily",
        schedule_value="08:30",
        retention_count=3,
        watch_enabled=True,
    )

    updated = database.update_job(
        job.id,
        "Documents (updated)",
        [source, tmp_path / "photos"],
        destination,
        schedule_type="interval",
        schedule_value="45",
        compress=True,
        retention_count=5,
        enabled=True,
        watch_enabled=False,
    )
    snapshot_id = database.record_snapshot(
        updated.id,
        source,
        destination / "2026-01-01_00-00-00",
        status="success",
        started_at="2026-01-01T00:00:00+00:00",
        completed_at="2026-01-01T00:00:02+00:00",
        duration_seconds=2.0,
        files_copied=2,
        files_linked=1,
        skipped_files=["ignored.tmp"],
        errors=[],
        bytes_copied=128,
    )
    database.add_file_index_entries(
        snapshot_id,
        [FileIndexEntry("notes.txt", 5, 1.0, "a" * 64)],
    )
    database.add_log("info", "Backup completed.", job_id=updated.id, snapshot_id=snapshot_id)

    assert database.get_job(job.id) == updated
    assert database.list_jobs(enabled_only=True) == [updated]
    snapshot = database.list_snapshots(job.id)[0]
    assert snapshot.files_copied == 2
    assert snapshot.files_linked == 1
    assert snapshot.skipped_files == ("ignored.tmp",)
    assert database.get_file_index(snapshot_id) == [
        FileIndexEntry("notes.txt", 5, 1.0, "a" * 64)
    ]
    assert database.list_logs()[0].message == "Backup completed."
    assert database.delete_job(job.id)
    assert not database.list_snapshots(job.id)


def test_job_validation(database: Database, tmp_path: Path) -> None:
    """Invalid job definitions are rejected before reaching SQLite."""
    with pytest.raises(ValueError):
        database.add_job("", [tmp_path], tmp_path / "backups")
    with pytest.raises(ValueError):
        database.add_job("Empty sources", [], tmp_path / "backups")
    with pytest.raises(ValueError):
        database.add_job(
            "No retention", [tmp_path], tmp_path / "backups", retention_count=0
        )
