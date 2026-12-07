"""Scheduled and manual execution of persisted backup jobs."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from safesync.core.backup_engine import BackupEngine, BackupResult, Progress
from safesync.core.cancellation import CancelToken
from safesync.core.watcher import FileWatcher
from safesync.data.database import Database, FileIndexEntry, Job

ProgressListener = Callable[[str, Progress], None]


@dataclass(frozen=True)
class JobRunResult:
    """Outcome of executing all source folders in one backup job."""

    job_id: str
    backups: tuple[BackupResult, ...]
    errors: tuple[str, ...]


class Scheduler:
    """Run database jobs on a schedule and optionally watch their source folders."""

    def __init__(
        self,
        database: Database,
        *,
        logger: logging.Logger | None = None,
        progress_listener: ProgressListener | None = None,
        enable_real_time: bool = True,
        debounce_seconds: float = 1.0,
    ) -> None:
        """Create a stopped scheduler connected to the job database."""
        if debounce_seconds < 0:
            raise ValueError("debounce_seconds cannot be negative.")
        self.database = database
        self.logger = logger or logging.getLogger(__name__)
        self.progress_listener = progress_listener
        self.enable_real_time = enable_real_time
        self.debounce_seconds = debounce_seconds
        self._scheduler = BackgroundScheduler()
        self._watchers: dict[str, FileWatcher] = {}
        self._watcher_paths: dict[str, tuple[Path, ...]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._active_tokens: dict[str, CancelToken] = {}
        self._guard = threading.RLock()

    @property
    def is_running(self) -> bool:
        """Return whether the background scheduler is active."""
        return self._scheduler.running

    @property
    def has_running_jobs(self) -> bool:
        """Return whether at least one backup job currently owns a run token."""
        with self._guard:
            return bool(self._active_tokens)

    def start(self) -> tuple[str, ...]:
        """Start timed jobs and enabled real-time watchers."""
        if not self._scheduler.running:
            self._scheduler.start()
        return self.refresh()

    def refresh(self) -> tuple[str, ...]:
        """Apply current enabled database jobs to the scheduler and watchers."""
        errors: list[str] = []
        jobs = self.database.list_jobs()
        scheduled_jobs = {
            scheduler_job.id: scheduler_job
            for scheduler_job in self._scheduler.get_jobs()
            if scheduler_job.id.startswith("safesync_")
        }
        desired_ids = {
            _scheduler_job_id(job.id)
            for job in jobs
            if job.enabled and job.schedule_type != "manual"
        }
        for stale_id in set(scheduled_jobs) - desired_ids:
            self._scheduler.remove_job(stale_id)
        for job in jobs:
            scheduler_id = _scheduler_job_id(job.id)
            if not job.enabled or job.schedule_type == "manual":
                continue
            try:
                trigger = self._trigger_for(job)
                self._scheduler.add_job(
                    self.run_job,
                    trigger=trigger,
                    args=(job.id,),
                    id=scheduler_id,
                    replace_existing=True,
                    coalesce=True,
                    max_instances=1,
                    misfire_grace_time=3600,
                )
            except (TypeError, ValueError) as error:
                if self._scheduler.get_job(scheduler_id) is not None:
                    self._scheduler.remove_job(scheduler_id)
                message = f"Could not schedule job {job.name}: {error}"
                errors.append(message)
                self.logger.error(message)
                self._record_log("ERROR", message, job.id)
        if self._scheduler.running:
            errors.extend(self._sync_watchers(jobs))
        return tuple(errors)

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop watchers and the background scheduler."""
        watcher_errors: list[str] = []
        for job_id, watcher in tuple(self._watchers.items()):
            try:
                watcher.stop()
            except (OSError, RuntimeError, TimeoutError) as error:
                message = f"Could not stop watcher for job {job_id}: {error}"
                watcher_errors.append(message)
                self.logger.exception(message)
            else:
                self._watchers.pop(job_id, None)
                self._watcher_paths.pop(job_id, None)
        if self._scheduler.running:
            self._scheduler.shutdown(wait=wait)
        if watcher_errors:
            raise RuntimeError("; ".join(watcher_errors))

    def run_job(
        self,
        job_id: str,
        *,
        progress_listener: ProgressListener | None = None,
        cancel_token: CancelToken | None = None,
    ) -> JobRunResult:
        """Run all sources in a job and persist each backup result."""
        with self._guard:
            lock = self._locks.setdefault(job_id, threading.Lock())
            if not lock.acquire(blocking=False):
                message = f"Job {job_id} is already running."
                self._record_log("WARNING", message, job_id)
                return JobRunResult(job_id, (), (message,))
            token = cancel_token or CancelToken()
            self._active_tokens[job_id] = token
        backups: list[BackupResult] = []
        errors: list[str] = []
        try:
            job = self.database.get_job(job_id)
            if job is None:
                message = f"Unknown backup job: {job_id}"
                return JobRunResult(job_id, (), (message,))
            if not job.enabled:
                message = f"Backup job is disabled: {job.name}"
                return JobRunResult(job_id, (), (message,))

            for index, source_path in enumerate(job.source_paths):
                started_at = _now()
                destination = _destination_for_source(job, source_path, index)
                engine = BackupEngine(
                    retention_count=job.retention_count,
                    compress=job.compress,
                    logger=self.logger,
                )
                listener = progress_listener or self.progress_listener
                callback = (
                    None
                    if listener is None
                    else lambda progress, current_id=job_id, current_listener=listener: (
                        current_listener(current_id, progress)
                    )
                )
                backup_result = engine.backup(
                    source_path,
                    destination,
                    progress_callback=callback,
                    cancel_token=token,
                )
                backups.append(backup_result)
                status = (
                    "success"
                    if backup_result.snapshot_path is not None
                    else "cancelled"
                    if backup_result.cancelled
                    else "failed"
                )
                completed_at = _now()
                snapshot_id: int | None = None
                try:
                    snapshot_id = self.database.record_snapshot(
                        job.id,
                        source_path,
                        backup_result.snapshot_path,
                        status=status,
                        started_at=started_at,
                        completed_at=completed_at,
                        duration_seconds=backup_result.duration_seconds,
                        files_copied=len(backup_result.files_copied),
                        files_linked=len(backup_result.files_linked),
                        skipped_files=backup_result.skipped_files,
                        errors=backup_result.errors,
                        bytes_copied=backup_result.bytes_copied,
                    )
                    if backup_result.snapshot_path is not None:
                        self._index_snapshot(snapshot_id, backup_result.snapshot_path)
                except (OSError, ValueError, sqlite3.Error) as error:
                    message = f"Could not record backup history for {source_path}: {error}"
                    errors.append(message)
                    self.logger.exception(message)
                if backup_result.errors:
                    errors.extend(backup_result.errors)
                log_level = (
                    "ERROR"
                    if status == "failed"
                    else "WARNING"
                    if backup_result.errors
                    else "INFO"
                )
                self._record_log(
                    log_level,
                    (
                        f"Backup {status} for {source_path}: "
                        + (
                            "; ".join(backup_result.errors)
                            if backup_result.errors
                            else str(backup_result.snapshot_path or "cancelled")
                        )
                    ),
                    job.id,
                    snapshot_id,
                )
        finally:
            with self._guard:
                self._active_tokens.pop(job_id, None)
            lock.release()
        return JobRunResult(job_id, tuple(backups), tuple(errors))

    def cancel_job(self, job_id: str) -> bool:
        """Request cancellation of a currently running job."""
        with self._guard:
            token = self._active_tokens.get(job_id)
        if token is None:
            return False
        token.cancel()
        return True

    def cancel_all_jobs(self) -> int:
        """Request cancellation for every currently running backup job."""
        with self._guard:
            tokens = tuple(self._active_tokens.values())
        for token in tokens:
            token.cancel()
        return len(tokens)

    def next_run_time(self, job_id: str) -> datetime | None:
        """Return a scheduled job's next run time, or `None` if not scheduled."""
        scheduled_job = self._scheduler.get_job(_scheduler_job_id(job_id))
        return None if scheduled_job is None else scheduled_job.next_run_time

    @staticmethod
    def _trigger_for(job: Job) -> BaseTrigger:
        trigger = build_trigger(job.schedule_type, job.schedule_value)
        if trigger is None:
            raise ValueError(f"Schedule type cannot be scheduled: {job.schedule_type}")
        return trigger

    def _sync_watchers(self, jobs: list[Job]) -> list[str]:
        errors: list[str] = []
        desired = {
            job.id: tuple(path.resolve() for path in job.source_paths)
            for job in jobs
            if job.enabled and job.watch_enabled
        } if self.enable_real_time else {}
        for job_id in set(self._watchers) - set(desired):
            watcher = self._watchers[job_id]
            try:
                watcher.stop()
            except (OSError, RuntimeError, TimeoutError) as error:
                message = f"Could not stop watcher for job {job_id}: {error}"
                errors.append(message)
                self.logger.exception(message)
            else:
                self._watchers.pop(job_id, None)
                self._watcher_paths.pop(job_id, None)
        for job_id, paths in desired.items():
            if self._watcher_paths.get(job_id) == paths:
                continue
            previous = self._watchers.get(job_id)
            if previous is not None:
                try:
                    previous.stop()
                except (OSError, RuntimeError, TimeoutError) as error:
                    message = f"Could not replace watcher for job {job_id}: {error}"
                    errors.append(message)
                    self.logger.exception(message)
                    continue
                self._watchers.pop(job_id, None)
                self._watcher_paths.pop(job_id, None)
            watcher = FileWatcher(
                paths,
                callback=lambda _path, current_id=job_id: self.run_job(current_id),
                debounce_seconds=self.debounce_seconds,
                logger=self.logger,
            )
            try:
                watcher.start()
            except (OSError, RuntimeError, ValueError) as error:
                message = f"Could not watch source folders for job {job_id}: {error}"
                errors.append(message)
                self.logger.exception(message)
                self._record_log("ERROR", message, job_id)
                continue
            self._watchers[job_id] = watcher
            self._watcher_paths[job_id] = paths
        return errors

    def _index_snapshot(self, snapshot_id: int, snapshot_path: Path) -> None:
        manifest_path = snapshot_path / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = [
            FileIndexEntry(
                relative_path=item["path"],
                size=item["size"],
                mtime=item["mtime"],
                sha256=item["sha256"],
            )
            for item in manifest["files"]
        ]
        self.database.add_file_index_entries(snapshot_id, entries)

    def _record_log(
        self,
        level: str,
        message: str,
        job_id: str | None,
        snapshot_id: int | None = None,
    ) -> None:
        try:
            self.database.add_log(
                level, message, job_id=job_id, snapshot_id=snapshot_id
            )
        except sqlite3.Error:
            self.logger.exception("Could not persist activity log: %s", message)


def _parse_clock(value: str | None) -> tuple[int, int]:
    if value is None or re.fullmatch(r"\d{2}:\d{2}", value) is None:
        raise ValueError("Schedule time must use HH:MM.")
    hour, minute = (int(part) for part in value.split(":"))
    if hour > 23 or minute > 59:
        raise ValueError("Schedule time must be a valid 24-hour time.")
    return hour, minute


def build_trigger(schedule_type: str, schedule_value: str | None) -> BaseTrigger | None:
    """Validate a schedule definition and return its APScheduler trigger."""
    if schedule_type == "manual":
        return None
    if schedule_type == "daily":
        hour, minute = _parse_clock(schedule_value)
        return CronTrigger(hour=hour, minute=minute)
    if schedule_type == "weekly":
        if not schedule_value or "@" not in schedule_value:
            raise ValueError("Weekly schedule must use weekday@HH:MM.")
        weekday, clock = schedule_value.split("@", maxsplit=1)
        if weekday.lower() not in (
            "mon",
            "tue",
            "wed",
            "thu",
            "fri",
            "sat",
            "sun",
        ):
            raise ValueError("Weekly weekday must be mon, tue, wed, thu, fri, sat, or sun.")
        hour, minute = _parse_clock(clock)
        return CronTrigger(day_of_week=weekday.lower(), hour=hour, minute=minute)
    if schedule_type == "interval":
        if schedule_value is None:
            raise ValueError("Interval schedule must specify minutes.")
        try:
            minutes = int(schedule_value)
        except ValueError as error:
            raise ValueError("Interval must be a positive number of minutes.") from error
        if minutes < 1:
            raise ValueError("Interval must be a positive number of minutes.")
        return IntervalTrigger(minutes=minutes)
    raise ValueError(f"Unknown schedule type: {schedule_type}")


def _destination_for_source(job: Job, source_path: Path, index: int) -> Path:
    if len(job.source_paths) == 1:
        return job.destination
    label = re.sub(r"[^A-Za-z0-9._-]+", "_", source_path.name).strip(" ._")
    if not label:
        label = "source"
    return job.destination / f"{index + 1:02d}_{label}"


def _scheduler_job_id(job_id: str) -> str:
    return f"safesync_{job_id}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
