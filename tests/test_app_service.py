"""Headless tests for the UI-facing application service."""

from pathlib import Path

import pytest

from safesync.core.scheduler import Scheduler
from safesync.data.database import Database
from safesync.data.settings import Settings, SettingsStore
from safesync.services.app_service import AppService


@pytest.fixture
def app_service(database: Database, tmp_path: Path) -> AppService:
    """Create an application service using only temporary persistent storage."""
    return AppService(
        database,
        SettingsStore(tmp_path / "settings.json"),
        scheduler=Scheduler(database, enable_real_time=False),
    )


def test_service_saves_and_runs_a_job(
    app_service: AppService, source_tree: tuple[Path, Path]
) -> None:
    """The service validates job input and coordinates backup persistence."""
    source, destination = source_tree
    app_service.validate_job_configuration(
        name="Documents",
        source_paths=[source],
        destination=destination,
        schedule_type="manual",
        schedule_value=None,
        retention_count=3,
    )
    job = app_service.save_job(
        job_id=None,
        name="Documents",
        source_paths=[source],
        destination=destination,
        schedule_type="manual",
        schedule_value=None,
        compress=False,
        retention_count=3,
        enabled=True,
        watch_enabled=False,
    )

    result = app_service.run_backup(job.id)

    assert result.backups[0].snapshot_path is not None
    summary = app_service.get_dashboard_summary()
    assert summary.last_snapshot is not None
    assert summary.total_size_bytes > 0
    assert summary.recent_activity[0].job_id == job.id


def test_service_restores_selected_files_and_rejects_empty_selection(
    app_service: AppService,
    source_tree: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Restore requests use the service facade and preserve explicit selection."""
    source, destination = source_tree
    job = app_service.save_job(
        job_id=None,
        name="Documents",
        source_paths=[source],
        destination=destination,
        schedule_type="manual",
        schedule_value=None,
        compress=False,
        retention_count=3,
        enabled=True,
        watch_enabled=False,
    )
    app_service.run_backup(job.id)
    snapshot = app_service.get_snapshots(job.id)[0]
    target = tmp_path / "restore"

    result = app_service.restore(
        job.id,
        snapshot.id,
        selected_paths=["documents/notes.txt"],
        target=target,
    )

    assert result.restored_files == ("documents/notes.txt",)
    assert (target / "documents" / "notes.txt").read_text(encoding="utf-8") == "first version"
    with pytest.raises(ValueError, match="Select at least one file"):
        app_service.restore(job.id, snapshot.id, selected_paths=())


def test_service_deletes_snapshot_files_and_history(
    app_service: AppService, source_tree: tuple[Path, Path]
) -> None:
    """Snapshot deletion removes only a complete snapshot belonging to the job."""
    source, destination = source_tree
    job = app_service.save_job(
        job_id=None,
        name="Documents",
        source_paths=[source],
        destination=destination,
        schedule_type="manual",
        schedule_value=None,
        compress=False,
        retention_count=3,
        enabled=True,
        watch_enabled=False,
    )
    app_service.run_backup(job.id)
    snapshot = app_service.get_snapshots(job.id)[0]

    assert app_service.delete_snapshot(job.id, snapshot.id)
    assert not snapshot.snapshot_path.exists()
    assert app_service.get_snapshots(job.id) == []


def test_service_persists_settings(app_service: AppService, tmp_path: Path) -> None:
    """Settings are exposed through the service without UI access to JSON."""
    settings = Settings(
        theme="dark",
        default_destination=tmp_path / "backups",
        default_retention_count=4,
        default_compress=True,
    )

    app_service.save_settings(settings)

    assert app_service.get_settings() == settings


def test_service_validates_schedule_before_saving(
    app_service: AppService, source_tree: tuple[Path, Path]
) -> None:
    """Malformed schedule values are rejected before creating a job."""
    source, destination = source_tree

    with pytest.raises(ValueError, match="24-hour time"):
        app_service.save_job(
            job_id=None,
            name="Bad schedule",
            source_paths=[source],
            destination=destination,
            schedule_type="daily",
            schedule_value="25:00",
            compress=False,
            retention_count=2,
            enabled=True,
            watch_enabled=False,
        )
    assert app_service.list_jobs() == []
