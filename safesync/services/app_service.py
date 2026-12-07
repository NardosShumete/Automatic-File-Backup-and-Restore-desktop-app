"""UI-facing orchestration for backup, restore, persistence, and scheduling."""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal, Sequence

from safesync.core.backup_engine import Progress, ProgressCallback
from safesync.core.cancellation import CancelToken
from safesync.core.restore_engine import RestoreEngine, RestoreResult
from safesync.core.scheduler import JobRunResult, Scheduler, build_trigger
from safesync.core.versioning import list_snapshots
from safesync.data.database import (
    Database,
    FileIndexEntry,
    Job,
    LogEntry,
    SnapshotRecord,
)
from safesync.data.settings import Settings, SettingsStore
from safesync.utils.paths import validate_disjoint_paths

ConflictPolicy = Literal["overwrite", "skip", "keep_both"]
ProgressListener = Callable[[Progress], None]


@dataclass(frozen=True)
class DashboardSummary:
    """Data needed to render the dashboard without direct database access."""

    jobs: tuple[Job, ...]
    last_snapshot: SnapshotRecord | None
    next_run_at: datetime | None
    total_size_bytes: int
    recent_activity: tuple[LogEntry, ...]
    errors: tuple[str, ...]


class AppService:
    """Expose application operations to UI views without leaking persistence details."""

    def __init__(
        self,
        database: Database,
        settings_store: SettingsStore,
        *,
        scheduler: Scheduler | None = None,
        restore_engine: RestoreEngine | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Create a service around the core and data layer APIs."""
        self.database = database
        self.settings_store = settings_store
        self.scheduler = scheduler or Scheduler(database)
        self.restore_engine = restore_engine or RestoreEngine()
        self.logger = logger or logging.getLogger(__name__)

    def start(self) -> tuple[str, ...]:
        """Start the scheduled jobs and real-time watchers."""
        return self.scheduler.start()

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop the scheduler and all source watchers."""
        self.scheduler.shutdown(wait=wait)

    @property
    def has_running_backups(self) -> bool:
        """Return whether a scheduled or manually started backup is active."""
        return self.scheduler.has_running_jobs

    def list_jobs(self, *, enabled_only: bool = False) -> list[Job]:
        """Return persisted backup jobs."""
        return self.database.list_jobs(enabled_only=enabled_only)

    def validate_job_configuration(
        self,
        *,
        name: str,
        source_paths: Sequence[Path],
        destination: Path,
        schedule_type: str,
        schedule_value: str | None,
        retention_count: int,
    ) -> None:
        """Validate job form values before a UI starts saving them."""
        if not name.strip():
            raise ValueError("Enter a name for this backup job.")
        if not source_paths:
            raise ValueError("Add at least one source folder.")
        if retention_count < 1:
            raise ValueError("Snapshots to keep must be at least 1.")
        build_trigger(schedule_type, schedule_value)
        destination_path = Path(destination).expanduser().resolve()
        for source in source_paths:
            source_path = Path(source).expanduser().resolve()
            if not source_path.is_dir():
                raise ValueError(f"Choose an existing source folder: {source_path}")
            validate_disjoint_paths(source_path, destination_path)

    def save_job(
        self,
        *,
        job_id: str | None,
        name: str,
        source_paths: Sequence[Path],
        destination: Path,
        schedule_type: str,
        schedule_value: str | None,
        compress: bool,
        retention_count: int,
        enabled: bool,
        watch_enabled: bool,
    ) -> Job:
        """Validate and save a job, then refresh scheduled execution."""
        for source in source_paths:
            validate_disjoint_paths(source, destination)
        build_trigger(schedule_type, schedule_value)
        if job_id is None:
            job = self.database.add_job(
                name,
                source_paths,
                destination,
                schedule_type=schedule_type,
                schedule_value=schedule_value,
                compress=compress,
                retention_count=retention_count,
                enabled=enabled,
                watch_enabled=watch_enabled,
            )
        else:
            job = self.database.update_job(
                job_id,
                name,
                source_paths,
                destination,
                schedule_type=schedule_type,
                schedule_value=schedule_value,
                compress=compress,
                retention_count=retention_count,
                enabled=enabled,
                watch_enabled=watch_enabled,
            )
        self._log_scheduler_refresh()
        return job

    def delete_job(self, job_id: str) -> bool:
        """Delete a job from persistence and refresh scheduler registrations."""
        deleted = self.database.delete_job(job_id)
        if deleted:
            self._log_scheduler_refresh()
        return deleted

    def run_backup(
        self,
        job_id: str,
        *,
        progress_callback: ProgressListener | None = None,
        cancel_token: CancelToken | None = None,
    ) -> JobRunResult:
        """Run a job immediately, forwarding progress and cancellation."""
        return self.scheduler.run_job(
            job_id,
            progress_listener=(
                None
                if progress_callback is None
                else lambda _job_id, progress: progress_callback(progress)
            ),
            cancel_token=cancel_token,
        )

    def cancel_backup(self, job_id: str) -> bool:
        """Request cancellation of a running job."""
        return self.scheduler.cancel_job(job_id)

    def cancel_all_backups(self) -> int:
        """Request cancellation of every currently running backup."""
        return self.scheduler.cancel_all_jobs()

    def get_snapshots(self, job_id: str) -> list[SnapshotRecord]:
        """Return snapshot history for one job, newest first."""
        return self.database.list_snapshots(job_id)

    def get_snapshot_files(self, snapshot_id: int) -> list[FileIndexEntry]:
        """Return the manifest file index for a snapshot."""
        return self.database.get_file_index(snapshot_id)

    def restore(
        self,
        job_id: str,
        snapshot_id: int,
        *,
        selected_paths: Sequence[str] | None = None,
        target: Path | None = None,
        conflict_policy: ConflictPolicy = "skip",
        progress_callback: ProgressListener | None = None,
        cancel_token: CancelToken | None = None,
    ) -> RestoreResult:
        """Restore all files or selected manifest paths from one snapshot."""
        snapshot = self.database.get_snapshot(snapshot_id)
        if snapshot is None or snapshot.job_id != job_id:
            raise ValueError("That backup snapshot is no longer available.")
        if snapshot.status != "success" or snapshot.snapshot_path is None:
            raise ValueError("Only completed successful snapshots can be restored.")
        if not snapshot.snapshot_path.is_dir():
            raise FileNotFoundError("The selected snapshot is no longer on the backup drive.")
        if selected_paths is None:
            return self.restore_engine.restore_snapshot(
                snapshot.snapshot_path,
                target,
                conflict_policy=conflict_policy,
                progress_callback=progress_callback,
                cancel_token=cancel_token,
            )
        if not selected_paths:
            raise ValueError("Select at least one file to restore.")

        started = time.monotonic()
        restored: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        bytes_restored = 0
        token = cancel_token or CancelToken()
        total = len(selected_paths)
        for index, relative_path in enumerate(selected_paths):
            if token.is_cancelled:
                return RestoreResult(
                    tuple(restored),
                    tuple(skipped),
                    tuple(errors),
                    bytes_restored,
                    time.monotonic() - started,
                    cancelled=True,
                )
            progress = (
                None
                if progress_callback is None
                else lambda current, offset=index: progress_callback(
                    Progress(
                        current.current_file,
                        offset + 1,
                        total,
                        current.phase,
                    )
                )
            )
            result = self.restore_engine.restore_file(
                snapshot.snapshot_path,
                relative_path,
                target,
                conflict_policy=conflict_policy,
                progress_callback=progress,
                cancel_token=token,
            )
            restored.extend(result.restored_files)
            skipped.extend(result.skipped_files)
            errors.extend(result.errors)
            bytes_restored += result.bytes_restored
            if result.cancelled:
                return RestoreResult(
                    tuple(restored),
                    tuple(skipped),
                    tuple(errors),
                    bytes_restored,
                    time.monotonic() - started,
                    cancelled=True,
                )
        return RestoreResult(
            tuple(restored),
            tuple(skipped),
            tuple(errors),
            bytes_restored,
            time.monotonic() - started,
        )

    def delete_snapshot(self, job_id: str, snapshot_id: int) -> bool:
        """Delete a confirmed snapshot after verifying it belongs to the job."""
        snapshot = self.database.get_snapshot(snapshot_id)
        job = self.database.get_job(job_id)
        if snapshot is None or job is None or snapshot.job_id != job_id:
            raise ValueError("That backup snapshot is no longer available.")
        if snapshot.snapshot_path is None or not snapshot.snapshot_path.is_dir():
            raise FileNotFoundError("The selected snapshot cannot be found on the backup drive.")
        snapshot_path = snapshot.snapshot_path.resolve()
        destination = job.destination.resolve()
        if destination not in snapshot_path.parents:
            raise ValueError("The selected snapshot is outside this job's backup destination.")
        if snapshot_path not in list_snapshots(snapshot_path.parent):
            raise ValueError("The selected folder is not a complete SafeSync snapshot.")
        shutil.rmtree(snapshot_path)
        if not self.database.delete_snapshot(snapshot_id):
            raise RuntimeError(
                "The snapshot files were removed, but their history could not be updated."
            )
        self.database.add_log(
            "WARNING",
            f"Deleted snapshot {snapshot_path}.",
            job_id=job_id,
        )
        return True

    def get_dashboard_summary(self, *, activity_limit: int = 8) -> DashboardSummary:
        """Collect dashboard metrics from job, snapshot, schedule, and log services."""
        jobs = self.database.list_jobs()
        snapshots = [
            snapshot
            for job in jobs
            for snapshot in self.database.list_snapshots(job.id)
        ]
        last_snapshot = max(snapshots, key=lambda item: item.completed_at, default=None)
        next_runs = [
            run_time
            for job in jobs
            if (run_time := self.scheduler.next_run_time(job.id)) is not None
        ]
        errors: list[str] = []
        total_size = self._total_backup_size(jobs, errors)
        return DashboardSummary(
            jobs=tuple(jobs),
            last_snapshot=last_snapshot,
            next_run_at=min(next_runs, default=None),
            total_size_bytes=total_size,
            recent_activity=tuple(self.database.list_logs(limit=activity_limit)),
            errors=tuple(errors),
        )

    def get_settings(self) -> Settings:
        """Return current persisted user preferences."""
        return self.settings_store.load()

    def save_settings(self, settings: Settings) -> None:
        """Persist validated user preferences."""
        self.settings_store.save(settings)

    def _total_backup_size(self, jobs: Sequence[Job], errors: list[str]) -> int:
        destinations = sorted(
            {job.destination.resolve() for job in jobs},
            key=lambda path: len(path.parts),
        )
        roots: list[Path] = []
        for destination in destinations:
            if not any(root == destination or root in destination.parents for root in roots):
                roots.append(destination)

        total = 0
        for root in roots:
            if not root.is_dir():
                continue

            def on_error(error: OSError) -> None:
                message = f"Could not calculate backup size for {error.filename}: {error}"
                errors.append(message)
                self.logger.warning(message)

            for folder, directories, filenames in os.walk(root, onerror=on_error):
                directories[:] = [
                    name for name in directories if not name.startswith(".tmp_")
                ]
                for filename in filenames:
                    path = Path(folder) / filename
                    try:
                        total += path.stat().st_size
                    except OSError as error:
                        on_error(error)
        return total

    def _log_scheduler_refresh(self) -> None:
        for error in self.scheduler.refresh():
            self.logger.error("Scheduler refresh issue: %s", error)
