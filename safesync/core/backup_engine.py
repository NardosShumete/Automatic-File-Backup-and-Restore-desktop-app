"""Create complete, versioned snapshots without modifying source files."""

from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import tempfile
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from safesync.core.cancellation import CancelToken, OperationCancelled
from safesync.core.hashing import CHUNK_SIZE, sha256_file
from safesync.core.versioning import (
    cleanup_stale_temporary_snapshots,
    list_snapshots,
    prune_snapshots,
)
from safesync.utils.paths import validate_disjoint_paths


@dataclass(frozen=True)
class Progress:
    """Progress information emitted during backup operations."""

    current_file: str
    completed_files: int
    total_files: int
    phase: str


ProgressCallback = Callable[[Progress], None]


class _BackupStorageError(OSError):
    """Indicate that writing snapshot data failed and the snapshot must abort."""


class _SourceReadError(OSError):
    """Identify a source read failure that can be reported as a skipped file."""


@dataclass(frozen=True)
class FileRecord:
    """Manifest metadata for one file in a snapshot."""

    path: str
    size: int
    mtime: float
    sha256: str
    mtime_ns: int


@dataclass(frozen=True)
class BackupResult:
    """Outcome of a backup request."""

    snapshot_path: Path | None
    files_copied: tuple[str, ...]
    files_linked: tuple[str, ...]
    skipped_files: tuple[str, ...]
    errors: tuple[str, ...]
    bytes_copied: int
    duration_seconds: float
    cancelled: bool = False


class BackupEngine:
    """Create full snapshots, using hard links for unchanged files when possible."""

    def __init__(
        self,
        retention_count: int = 10,
        compress: bool = False,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize backup policies shared by subsequent backup calls."""
        if retention_count < 1:
            raise ValueError("retention_count must be at least 1.")
        self.retention_count = retention_count
        self.compress = compress
        self.logger = logger or logging.getLogger(__name__)

    def backup(
        self,
        source: Path,
        destination: Path,
        *,
        progress_callback: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> BackupResult:
        """Create a complete snapshot of `source` under `destination`."""
        started = time.monotonic()
        source = Path(source).expanduser().resolve()
        destination = Path(destination).expanduser().resolve()
        token = cancel_token or CancelToken()
        copied: list[str] = []
        linked: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        bytes_copied = 0
        temporary: Path | None = None
        snapshot_path: Path | None = None
        cancelled = False

        try:
            self._validate_paths(source, destination)
            destination.mkdir(parents=True, exist_ok=True)
            for stale_path in cleanup_stale_temporary_snapshots(destination):
                self.logger.info("Removed stale temporary snapshot %s", stale_path)

            previous_snapshot, previous_records = self._latest_manifest(destination)
            source_files, walk_errors = self._collect_files(source)
            skipped.extend(walk_errors)
            snapshot_name = self._new_snapshot_name(destination)
            temporary = destination / f".tmp_{snapshot_name}_{uuid.uuid4().hex}"
            temporary.mkdir()
            snapshot_path = destination / snapshot_name

            records: list[FileRecord] = []
            if self.compress:
                (temporary / "snapshot.zip").touch()
                records, copied, skipped_more, errors_more, bytes_copied = (
                    self._write_zip_snapshot(
                        source,
                        temporary / "snapshot.zip",
                        source_files,
                        previous_records,
                        progress_callback,
                        token,
                    )
                )
            else:
                files_root = temporary / "files"
                files_root.mkdir()
                (
                    records,
                    copied,
                    linked,
                    skipped_more,
                    errors_more,
                    bytes_copied,
                ) = self._write_folder_snapshot(
                    source,
                    files_root,
                    previous_snapshot,
                    source_files,
                    previous_records,
                    progress_callback,
                    token,
                )
            skipped.extend(skipped_more)
            errors.extend(errors_more)
            manifest = {
                "version": 1,
                "source": str(source),
                "created_at": datetime.now().astimezone().isoformat(),
                "compressed": self.compress,
                "files": [asdict(record) for record in records],
            }
            manifest_text = json.dumps(manifest, indent=2, sort_keys=True)
            (temporary / "manifest.json").write_text(manifest_text, encoding="utf-8")
            if self.compress:
                with zipfile.ZipFile(
                    temporary / "snapshot.zip", mode="a", compression=zipfile.ZIP_DEFLATED
                ) as archive:
                    archive.writestr("manifest.json", manifest_text)
            token.raise_if_cancelled()
            if snapshot_path.exists():
                raise FileExistsError(f"Snapshot already exists: {snapshot_path}")
            temporary.rename(snapshot_path)
            temporary = None
            try:
                prune_snapshots(destination, self.retention_count, logger=self.logger)
            except OSError as error:
                errors.append(f"Snapshot saved, but retention cleanup failed: {error}")
            self.logger.info("Created snapshot %s", snapshot_path)
        except OperationCancelled:
            cancelled = True
            snapshot_path = None
            self.logger.info("Backup cancelled for %s", source)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            errors.append(str(error))
            snapshot_path = None
            self.logger.exception("Backup failed for %s", source)
        finally:
            if temporary is not None:
                try:
                    shutil.rmtree(temporary)
                except FileNotFoundError:
                    pass
                except OSError as error:
                    errors.append(
                        f"Could not remove incomplete temporary snapshot {temporary}: {error}"
                    )
                    self.logger.exception(
                        "Could not remove incomplete temporary snapshot %s", temporary
                    )

        return BackupResult(
            snapshot_path=snapshot_path,
            files_copied=tuple(copied),
            files_linked=tuple(linked),
            skipped_files=tuple(skipped),
            errors=tuple(errors),
            bytes_copied=bytes_copied,
            duration_seconds=time.monotonic() - started,
            cancelled=cancelled,
        )

    @staticmethod
    def _validate_paths(source: Path, destination: Path) -> None:
        if not source.is_dir():
            raise ValueError(f"Source folder does not exist: {source}")
        validate_disjoint_paths(source, destination)

    @staticmethod
    def _collect_files(source: Path) -> tuple[list[Path], list[str]]:
        files: list[Path] = []
        errors: list[str] = []

        def on_error(error: OSError) -> None:
            path = error.filename or str(source)
            errors.append(path)
            logging.getLogger(__name__).warning("Could not read source path %s: %s", path, error)

        for root, directories, filenames in os.walk(source, onerror=on_error, followlinks=False):
            root_path = Path(root)
            for directory in list(directories):
                directory_path = root_path / directory
                if directory_path.is_symlink():
                    directories.remove(directory)
                    errors.append(str(directory_path))
                    logging.getLogger(__name__).warning(
                        "Skipping symbolic-link directory %s", directory_path
                    )
            files.extend(root_path / filename for filename in filenames)
        files.sort(key=lambda path: path.relative_to(source).as_posix())
        return files, errors

    @staticmethod
    def _load_manifest(snapshot: Path) -> dict[str, FileRecord] | None:
        try:
            raw_manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
            return {
                item["path"]: FileRecord(**item)
                for item in raw_manifest.get("files", [])
            }
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _latest_manifest(
        self, destination: Path
    ) -> tuple[Path | None, dict[str, FileRecord]]:
        for snapshot in reversed(list_snapshots(destination)):
            records = self._load_manifest(snapshot)
            if records is not None:
                return snapshot, records
        return None, {}

    @staticmethod
    def _new_snapshot_name(destination: Path) -> str:
        base = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        name = base
        suffix = 1
        while (destination / name).exists():
            name = f"{base}_{suffix}"
            suffix += 1
        return name

    @staticmethod
    def _record(path: Path, source: Path, digest: str, file_stat: os.stat_result) -> FileRecord:
        return FileRecord(
            path=path.relative_to(source).as_posix(),
            size=file_stat.st_size,
            mtime=file_stat.st_mtime,
            sha256=digest,
            mtime_ns=file_stat.st_mtime_ns,
        )

    @staticmethod
    def _same_metadata(file_stat: os.stat_result, previous: FileRecord | None) -> bool:
        return (
            previous is not None
            and file_stat.st_size == previous.size
            and file_stat.st_mtime_ns == previous.mtime_ns
        )

    @staticmethod
    def _stable_stat(path: Path, initial: os.stat_result) -> bool:
        current = path.stat()
        return (
            current.st_size == initial.st_size
            and current.st_mtime_ns == initial.st_mtime_ns
        )

    def _write_folder_snapshot(
        self,
        source: Path,
        files_root: Path,
        previous_snapshot: Path | None,
        source_files: list[Path],
        previous_records: dict[str, FileRecord],
        progress_callback: ProgressCallback | None,
        token: CancelToken,
    ) -> tuple[list[FileRecord], list[str], list[str], list[str], list[str], int]:
        records: list[FileRecord] = []
        copied: list[str] = []
        linked: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        bytes_copied = 0
        for index, source_file in enumerate(source_files, start=1):
            token.raise_if_cancelled()
            relative = source_file.relative_to(source).as_posix()
            prior = previous_records.get(relative)
            destination_file = files_root.joinpath(*Path(relative).parts)
            destination_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                initial = source_file.stat()
                if not stat.S_ISREG(initial.st_mode):
                    raise OSError("Not a regular file.")
                unchanged = self._same_metadata(initial, prior)
                digest = prior.sha256 if unchanged and prior is not None else sha256_file(
                    source_file, token
                )
                if not self._stable_stat(source_file, initial):
                    raise OSError("Source file changed while being backed up.")
                previous_file = (
                    previous_snapshot / "files" / Path(relative)
                    if previous_snapshot is not None
                    else None
                )
                if (
                    unchanged
                    and previous_file is not None
                    and previous_file.is_file()
                ):
                    try:
                        os.link(previous_file, destination_file)
                        linked.append(relative)
                    except OSError:
                        bytes_copied += self._copy_file(
                            previous_file, destination_file, digest, token
                        )
                        copied.append(relative)
                else:
                    bytes_copied += self._copy_file(source_file, destination_file, digest, token)
                    copied.append(relative)
                records.append(self._record(source_file, source, digest, initial))
            except OperationCancelled:
                raise
            except _BackupStorageError:
                raise
            except OSError as error:
                skipped.append(relative)
                errors.append(f"{relative}: {error}")
                try:
                    destination_file.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    raise _BackupStorageError(
                        f"Could not remove incomplete file {destination_file}: {cleanup_error}"
                    ) from cleanup_error
                self.logger.warning(
                    "Skipping unreadable or changing file %s: %s", source_file, error
                )
            self._notify(
                progress_callback,
                Progress(relative, index, len(source_files), "backup"),
                errors,
            )
        return records, copied, linked, skipped, errors, bytes_copied

    @staticmethod
    def _copy_file(
        source: Path, destination: Path, expected_digest: str, token: CancelToken
    ) -> int:
        import hashlib

        digest = hashlib.sha256()
        bytes_written = 0
        try:
            with source.open("rb") as source_handle:
                try:
                    target_handle = destination.open("wb")
                except OSError as error:
                    raise _BackupStorageError(str(error)) from error
                with target_handle:
                    while True:
                        token.raise_if_cancelled()
                        try:
                            chunk = source_handle.read(CHUNK_SIZE)
                        except OSError as error:
                            raise _SourceReadError(str(error)) from error
                        if not chunk:
                            break
                        try:
                            written = target_handle.write(chunk)
                            if written != len(chunk):
                                raise OSError("Incomplete write.")
                        except OSError as error:
                            raise _BackupStorageError(str(error)) from error
                        digest.update(chunk)
                        bytes_written += len(chunk)
                    try:
                        target_handle.flush()
                    except OSError as error:
                        raise _BackupStorageError(str(error)) from error
            try:
                shutil.copystat(source, destination)
            except OSError as error:
                raise _BackupStorageError(str(error)) from error
            if digest.hexdigest() != expected_digest:
                raise OSError("Source file changed while being copied.")
            return bytes_written
        except (OSError, OperationCancelled):
            try:
                destination.unlink(missing_ok=True)
            except OSError as cleanup_error:
                raise _BackupStorageError(
                    f"Could not remove incomplete file {destination}: {cleanup_error}"
                ) from cleanup_error
            raise

    def _write_zip_snapshot(
        self,
        source: Path,
        archive_path: Path,
        source_files: list[Path],
        previous_records: dict[str, FileRecord],
        progress_callback: ProgressCallback | None,
        token: CancelToken,
    ) -> tuple[list[FileRecord], list[str], list[str], list[str], int]:
        import hashlib

        records: list[FileRecord] = []
        copied: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        bytes_copied = 0
        with zipfile.ZipFile(
            archive_path, mode="w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as archive:
            for index, source_file in enumerate(source_files, start=1):
                token.raise_if_cancelled()
                relative = source_file.relative_to(source).as_posix()
                try:
                    initial = source_file.stat()
                    if not stat.S_ISREG(initial.st_mode):
                        raise OSError("Not a regular file.")
                    prior = previous_records.get(relative)
                    unchanged = self._same_metadata(initial, prior)
                    digest = hashlib.sha256()
                    file_bytes = 0
                    with source_file.open("rb") as source_handle:
                        try:
                            staging = tempfile.TemporaryFile(mode="w+b")
                        except OSError as error:
                            raise _BackupStorageError(str(error)) from error
                        with staging:
                            while True:
                                token.raise_if_cancelled()
                                try:
                                    chunk = source_handle.read(CHUNK_SIZE)
                                except OSError as error:
                                    raise _SourceReadError(str(error)) from error
                                if not chunk:
                                    break
                                try:
                                    staging.write(chunk)
                                except OSError as error:
                                    raise _BackupStorageError(str(error)) from error
                                digest.update(chunk)
                                file_bytes += len(chunk)
                            if not self._stable_stat(source_file, initial):
                                raise OSError("Source file changed while being backed up.")
                            file_digest = digest.hexdigest()
                            if unchanged and prior is not None and file_digest != prior.sha256:
                                raise OSError("Source file changed without a metadata change.")
                            try:
                                staging.seek(0)
                            except OSError as error:
                                raise _BackupStorageError(str(error)) from error
                            try:
                                archive_handle = archive.open(relative, mode="w")
                                with archive_handle:
                                    while True:
                                        token.raise_if_cancelled()
                                        chunk = staging.read(CHUNK_SIZE)
                                        if not chunk:
                                            break
                                        try:
                                            written = archive_handle.write(chunk)
                                            if written != len(chunk):
                                                raise OSError("Incomplete ZIP write.")
                                        except OSError as error:
                                            raise _BackupStorageError(str(error)) from error
                            except _BackupStorageError:
                                raise
                            except OSError as error:
                                raise _BackupStorageError(str(error)) from error
                    records.append(
                        self._record(source_file, source, digest.hexdigest(), initial)
                    )
                    copied.append(relative)
                    bytes_copied += file_bytes
                except OperationCancelled:
                    raise
                except _BackupStorageError:
                    raise
                except OSError as error:
                    skipped.append(relative)
                    errors.append(f"{relative}: {error}")
                    self.logger.warning(
                        "Skipping unreadable or changing file %s: %s", source_file, error
                    )
                self._notify(
                    progress_callback,
                    Progress(relative, index, len(source_files), "backup"),
                    errors,
                )
        return records, copied, skipped, errors, bytes_copied

    def _notify(
        self,
        callback: ProgressCallback | None,
        progress: Progress,
        errors: list[str],
    ) -> None:
        if callback is None:
            return
        try:
            callback(progress)
        except Exception as error:
            message = f"Progress callback failed: {error}"
            errors.append(message)
            self.logger.exception(message)
