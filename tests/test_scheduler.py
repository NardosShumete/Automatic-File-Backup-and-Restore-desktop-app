"""Tests for scheduled and manual job execution."""

from pathlib import Path

import pytest

from safesync.core.scheduler import Scheduler
from safesync.data.database import Database


def test_run_job_persists_backup_and_index(
    database: Database, source_tree: tuple[Path, Path]
) -> None:
    """Manual job execution saves a snapshot, file index, and activity log."""
    source, destination = source_tree
    job = database.add_job("Daily backup", [source], destination)
    scheduler = Scheduler(database)

    result = scheduler.run_job(job.id)

    assert len(result.backups) == 1
    assert result.backups[0].snapshot_path is not None
    snapshots = database.list_snapshots(job.id)
    assert len(snapshots) == 1
    assert snapshots[0].status == "success"
    assert snapshots[0].files_copied == 2
    assert {item.relative_path for item in database.get_file_index(snapshots[0].id)} == {
        "documents/notes.txt",
        "image.bin",
    }
    assert database.list_logs()[0].level == "INFO"
    scheduler.shutdown()


def test_multiple_sources_use_separate_destinations(
    database: Database, tmp_path: Path
) -> None:
    """A job with multiple folders keeps their snapshots in separate subfolders."""
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "same.txt").write_text("first", encoding="utf-8")
    (second / "same.txt").write_text("second", encoding="utf-8")
    destination = tmp_path / "backups"
    job = database.add_job("Multi-source", [first, second], destination)
    scheduler = Scheduler(database)

    result = scheduler.run_job(job.id)

    assert len(result.backups) == 2
    assert all(backup.snapshot_path is not None for backup in result.backups)
    assert result.backups[0].snapshot_path.parent != result.backups[1].snapshot_path.parent
    scheduler.shutdown()


def test_schedule_trigger_validation(database: Database, tmp_path: Path) -> None:
    """Daily, weekly, and interval schedule values create APScheduler triggers."""
    source = tmp_path / "source"
    destination = tmp_path / "backups"
    job = database.add_job(
        "Daily", [source], destination, schedule_type="daily", schedule_value="08:30"
    )

    assert Scheduler._trigger_for(job).__class__.__name__ == "CronTrigger"
    weekly = database.update_job(
        job.id,
        "Weekly",
        [source],
        destination,
        schedule_type="weekly",
        schedule_value="mon@08:30",
        compress=False,
        retention_count=10,
        enabled=True,
        watch_enabled=False,
    )
    assert Scheduler._trigger_for(weekly).__class__.__name__ == "CronTrigger"
    interval = database.update_job(
        job.id,
        "Interval",
        [source],
        destination,
        schedule_type="interval",
        schedule_value="15",
        compress=False,
        retention_count=10,
        enabled=True,
        watch_enabled=False,
    )
    assert Scheduler._trigger_for(interval).__class__.__name__ == "IntervalTrigger"


def test_invalid_schedule_is_rejected(database: Database, tmp_path: Path) -> None:
    """Malformed schedule values fail with a clear validation error."""
    source = tmp_path / "source"
    job = database.add_job(
        "Bad time",
        [source],
        tmp_path / "backups",
        schedule_type="daily",
        schedule_value="25:90",
    )

    with pytest.raises(ValueError, match="valid 24-hour time"):
        Scheduler._trigger_for(job)


def test_scheduler_start_registers_persisted_jobs(
    database: Database, tmp_path: Path
) -> None:
    """Starting the scheduler loads persisted time-based jobs without errors."""
    database.add_job(
        "Interval backup",
        [tmp_path / "source"],
        tmp_path / "backups",
        schedule_type="interval",
        schedule_value="60",
    )
    scheduler = Scheduler(database, enable_real_time=False)

    errors = scheduler.start()

    assert not errors
    assert scheduler.is_running
    scheduler.shutdown()
