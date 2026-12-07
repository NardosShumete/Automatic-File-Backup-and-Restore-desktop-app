"""SQLite persistence for backup jobs, snapshots, file indexes, and logs."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Sequence

from safesync.utils.paths import validate_disjoint_paths


@dataclass(frozen=True)
class Job:
    """Persisted backup job configuration."""

    id: str
    name: str
    source_paths: tuple[Path, ...]
    destination: Path
    schedule_type: str
    schedule_value: str | None
    compress: bool
    retention_count: int
    enabled: bool
    watch_enabled: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class SnapshotRecord:
    """Persisted result for one source-folder snapshot."""

    id: int
    job_id: str
    source_path: Path
    snapshot_path: Path | None
    status: str
    started_at: str
    completed_at: str
    duration_seconds: float
    files_copied: int
    files_linked: int
    skipped_files: tuple[str, ...]
    errors: tuple[str, ...]
    bytes_copied: int


@dataclass(frozen=True)
class FileIndexEntry:
    """Manifest metadata indexed for one snapshot file."""

    relative_path: str
    size: int
    mtime: float
    sha256: str


@dataclass(frozen=True)
class LogEntry:
    """Persisted application activity or error message."""

    id: int
    timestamp: str
    level: str
    message: str
    job_id: str | None
    snapshot_id: int | None


class Database:
    """Thread-safe SQLite access using a short-lived connection per operation."""

    def __init__(
        self, path: Path, logger: logging.Logger | None = None
    ) -> None:
        """Create the database file and initialize its schema."""
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.logger = logger or logging.getLogger(__name__)
        self.initialize()

    def initialize(self) -> None:
        """Create all Phase 2 tables if they do not already exist."""
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source_paths TEXT NOT NULL,
                    destination TEXT NOT NULL,
                    schedule_type TEXT NOT NULL
                        CHECK (schedule_type IN ('manual', 'daily', 'weekly', 'interval')),
                    schedule_value TEXT,
                    compress INTEGER NOT NULL DEFAULT 0,
                    retention_count INTEGER NOT NULL CHECK (retention_count >= 1),
                    enabled INTEGER NOT NULL DEFAULT 1,
                    watch_enabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    source_path TEXT NOT NULL,
                    snapshot_path TEXT,
                    status TEXT NOT NULL
                        CHECK (status IN ('success', 'failed', 'cancelled')),
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    files_copied INTEGER NOT NULL,
                    files_linked INTEGER NOT NULL DEFAULT 0,
                    skipped_files TEXT NOT NULL,
                    errors TEXT NOT NULL,
                    bytes_copied INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS snapshots_job_completed
                    ON snapshots(job_id, completed_at);
                CREATE TABLE IF NOT EXISTS file_index (
                    snapshot_id INTEGER NOT NULL
                        REFERENCES snapshots(id) ON DELETE CASCADE,
                    relative_path TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    sha256 TEXT NOT NULL,
                    PRIMARY KEY (snapshot_id, relative_path)
                );
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    job_id TEXT REFERENCES jobs(id) ON DELETE SET NULL,
                    snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE SET NULL
                );
                """
            )

    def add_job(
        self,
        name: str,
        source_paths: Sequence[Path],
        destination: Path,
        *,
        schedule_type: str = "manual",
        schedule_value: str | None = None,
        compress: bool = False,
        retention_count: int = 10,
        enabled: bool = True,
        watch_enabled: bool = False,
    ) -> Job:
        """Create and return a validated backup job."""
        sources = _validate_job_values(
            name, source_paths, destination, retention_count, schedule_type
        )
        job_id = uuid.uuid4().hex
        now = _now()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO jobs (
                    id, name, source_paths, destination, schedule_type, schedule_value,
                    compress, retention_count, enabled, watch_enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    name.strip(),
                    json.dumps([str(path) for path in sources]),
                    str(Path(destination).expanduser().resolve()),
                    schedule_type,
                    schedule_value,
                    int(compress),
                    retention_count,
                    int(enabled),
                    int(watch_enabled),
                    now,
                    now,
                ),
            )
        job = self.get_job(job_id)
        if job is None:
            raise sqlite3.DatabaseError("Inserted job could not be read back.")
        return job

    def update_job(
        self,
        job_id: str,
        name: str,
        source_paths: Sequence[Path],
        destination: Path,
        *,
        schedule_type: str,
        schedule_value: str | None,
        compress: bool,
        retention_count: int,
        enabled: bool,
        watch_enabled: bool,
    ) -> Job:
        """Replace a job's settings and return its updated record."""
        sources = _validate_job_values(
            name, source_paths, destination, retention_count, schedule_type
        )
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE jobs SET name = ?, source_paths = ?, destination = ?,
                    schedule_type = ?, schedule_value = ?, compress = ?,
                    retention_count = ?, enabled = ?, watch_enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name.strip(),
                    json.dumps([str(path) for path in sources]),
                    str(Path(destination).expanduser().resolve()),
                    schedule_type,
                    schedule_value,
                    int(compress),
                    retention_count,
                    int(enabled),
                    int(watch_enabled),
                    _now(),
                    job_id,
                ),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"Unknown job: {job_id}")
        job = self.get_job(job_id)
        if job is None:
            raise sqlite3.DatabaseError("Updated job could not be read back.")
        return job

    def get_job(self, job_id: str) -> Job | None:
        """Return one job or `None` when the ID is unknown."""
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else _job_from_row(row)

    def list_jobs(self, *, enabled_only: bool = False) -> list[Job]:
        """Return jobs ordered by name."""
        query = "SELECT * FROM jobs"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY name COLLATE NOCASE, id"
        with self._connection() as connection:
            rows = connection.execute(query).fetchall()
        return [_job_from_row(row) for row in rows]

    def delete_job(self, job_id: str) -> bool:
        """Delete a job and its snapshots, returning whether it existed."""
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cursor.rowcount > 0

    def record_snapshot(
        self,
        job_id: str,
        source_path: Path,
        snapshot_path: Path | None,
        *,
        status: str,
        started_at: str,
        completed_at: str,
        duration_seconds: float,
        files_copied: int,
        files_linked: int = 0,
        skipped_files: Sequence[str],
        errors: Sequence[str],
        bytes_copied: int,
    ) -> int:
        """Persist a backup attempt and return its snapshot-history ID."""
        if status not in ("success", "failed", "cancelled"):
            raise ValueError(f"Unknown snapshot status: {status}")
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO snapshots (
                    job_id, source_path, snapshot_path, status, started_at,
                    completed_at, duration_seconds, files_copied, skipped_files,
                    files_linked, errors, bytes_copied
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    str(Path(source_path).expanduser()),
                    None if snapshot_path is None else str(snapshot_path),
                    status,
                    started_at,
                    completed_at,
                    duration_seconds,
                    files_copied,
                    json.dumps(list(skipped_files)),
                    files_linked,
                    json.dumps(list(errors)),
                    bytes_copied,
                ),
            )
            return int(cursor.lastrowid)

    def list_snapshots(
        self, job_id: str, *, limit: int | None = None
    ) -> list[SnapshotRecord]:
        """Return a job's snapshot history, newest first."""
        query = "SELECT * FROM snapshots WHERE job_id = ? ORDER BY completed_at DESC, id DESC"
        parameters: tuple[object, ...] = (job_id,)
        if limit is not None:
            if limit < 1:
                raise ValueError("limit must be at least 1.")
            query += " LIMIT ?"
            parameters += (limit,)
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [_snapshot_from_row(row) for row in rows]

    def get_snapshot(self, snapshot_id: int) -> SnapshotRecord | None:
        """Return one snapshot-history record by its database ID."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM snapshots WHERE id = ?", (snapshot_id,)
            ).fetchone()
        return None if row is None else _snapshot_from_row(row)

    def delete_snapshot(self, snapshot_id: int) -> bool:
        """Delete a snapshot-history record and its indexed files."""
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM snapshots WHERE id = ?", (snapshot_id,))
        return cursor.rowcount > 0

    def add_file_index_entries(
        self, snapshot_id: int, entries: Iterable[FileIndexEntry]
    ) -> None:
        """Persist manifest entries for a successful snapshot."""
        with self._connection() as connection:
            connection.executemany(
                """
                INSERT OR REPLACE INTO file_index (
                    snapshot_id, relative_path, size, mtime, sha256
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        snapshot_id,
                        entry.relative_path,
                        entry.size,
                        entry.mtime,
                        entry.sha256,
                    )
                    for entry in entries
                ],
            )

    def get_file_index(self, snapshot_id: int) -> list[FileIndexEntry]:
        """Return file-index rows for one snapshot in path order."""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT relative_path, size, mtime, sha256 FROM file_index "
                "WHERE snapshot_id = ? ORDER BY relative_path",
                (snapshot_id,),
            ).fetchall()
        return [
            FileIndexEntry(
                relative_path=row["relative_path"],
                size=row["size"],
                mtime=row["mtime"],
                sha256=row["sha256"],
            )
            for row in rows
        ]

    def add_log(
        self,
        level: str,
        message: str,
        *,
        job_id: str | None = None,
        snapshot_id: int | None = None,
    ) -> int:
        """Persist one activity or error message and return its ID."""
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO logs (timestamp, level, message, job_id, snapshot_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (_now(), level.upper(), message, job_id, snapshot_id),
            )
            return int(cursor.lastrowid)

    def list_logs(self, *, limit: int = 100) -> list[LogEntry]:
        """Return the newest activity messages first."""
        if limit < 1:
            raise ValueError("limit must be at least 1.")
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            LogEntry(
                id=row["id"],
                timestamp=row["timestamp"],
                level=row["level"],
                message=row["message"],
                job_id=row["job_id"],
                snapshot_id=row["snapshot_id"],
            )
            for row in rows
        ]

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def _validate_job_values(
    name: str,
    source_paths: Sequence[Path],
    destination: Path,
    retention_count: int,
    schedule_type: str,
) -> tuple[Path, ...]:
    if not name.strip():
        raise ValueError("Job name cannot be empty.")
    if not source_paths:
        raise ValueError("A job must include at least one source folder.")
    if retention_count < 1:
        raise ValueError("retention_count must be at least 1.")
    if schedule_type not in ("manual", "daily", "weekly", "interval"):
        raise ValueError(f"Unknown schedule type: {schedule_type}")
    sources = tuple(Path(path).expanduser().resolve() for path in source_paths)
    destination_path = Path(destination).expanduser().resolve()
    for source in sources:
        validate_disjoint_paths(source, destination_path)
    return sources


def _job_from_row(row: sqlite3.Row) -> Job:
    return Job(
        id=row["id"],
        name=row["name"],
        source_paths=tuple(Path(item) for item in json.loads(row["source_paths"])),
        destination=Path(row["destination"]),
        schedule_type=row["schedule_type"],
        schedule_value=row["schedule_value"],
        compress=bool(row["compress"]),
        retention_count=row["retention_count"],
        enabled=bool(row["enabled"]),
        watch_enabled=bool(row["watch_enabled"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _snapshot_from_row(row: sqlite3.Row) -> SnapshotRecord:
    return SnapshotRecord(
        id=row["id"],
        job_id=row["job_id"],
        source_path=Path(row["source_path"]),
        snapshot_path=None if row["snapshot_path"] is None else Path(row["snapshot_path"]),
        status=row["status"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        duration_seconds=row["duration_seconds"],
        files_copied=row["files_copied"],
        files_linked=row["files_linked"],
        skipped_files=tuple(json.loads(row["skipped_files"])),
        errors=tuple(json.loads(row["errors"])),
        bytes_copied=row["bytes_copied"],
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
