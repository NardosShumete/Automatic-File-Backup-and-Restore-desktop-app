"""Safe restoration and SHA-256 verification for SafeSync snapshots."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable, Literal

from safesync.core.backup_engine import FileRecord, Progress, ProgressCallback
from safesync.core.cancellation import CancelToken, OperationCancelled
from safesync.core.hashing import CHUNK_SIZE

ConflictPolicy = Literal["overwrite", "skip", "keep_both"]


@dataclass(frozen=True)
class RestoreResult:
    """Outcome of a restore request."""

    restored_files: tuple[str, ...]
    skipped_files: tuple[str, ...]
    errors: tuple[str, ...]
    bytes_restored: int
    duration_seconds: float
    cancelled: bool = False


@dataclass(frozen=True)
class IntegrityResult:
    """Outcome of a snapshot integrity check."""

    valid: bool
    verified_files: int
    errors: tuple[str, ...]


class RestoreEngine:
    """Restore files from folder or ZIP snapshots without unsafe extraction."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        """Initialize the restore engine."""
        self.logger = logger or logging.getLogger(__name__)

    def restore_snapshot(
        self,
        snapshot: Path,
        target: Path | None = None,
        *,
        conflict_policy: ConflictPolicy = "skip",
        progress_callback: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> RestoreResult:
        """Restore every file from a snapshot to its original or chosen root."""
        return self._restore(
            snapshot,
            target,
            conflict_policy=conflict_policy,
            progress_callback=progress_callback,
            cancel_token=cancel_token,
        )

    def restore_file(
        self,
        snapshot: Path,
        relative_path: str,
        target: Path | None = None,
        *,
        conflict_policy: ConflictPolicy = "skip",
        progress_callback: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> RestoreResult:
        """Restore one manifest file while preserving its relative path."""
        return self._restore(
            snapshot,
            target,
            selected_path=relative_path,
            conflict_policy=conflict_policy,
            progress_callback=progress_callback,
            cancel_token=cancel_token,
        )

    def restore_folder(
        self,
        snapshot: Path,
        relative_folder: str,
        target: Path | None = None,
        *,
        conflict_policy: ConflictPolicy = "skip",
        progress_callback: ProgressCallback | None = None,
        cancel_token: CancelToken | None = None,
    ) -> RestoreResult:
        """Restore files beneath one relative folder."""
        return self._restore(
            snapshot,
            target,
            selected_folder_prefix=relative_folder,
            conflict_policy=conflict_policy,
            progress_callback=progress_callback,
            cancel_token=cancel_token,
        )

    def verify_snapshot(self, snapshot: Path) -> IntegrityResult:
        """Verify each stored file against its manifest SHA-256 digest."""
        snapshot = Path(snapshot).expanduser().resolve()
        errors: list[str] = []
        verified = 0
        try:
            records, folder_root, archive_path = _load_snapshot(snapshot)
            archive: zipfile.ZipFile | None = None
            if archive_path is not None:
                archive = zipfile.ZipFile(archive_path, mode="r")
                _validate_archive_entries(archive)
            try:
                for record in records:
                    try:
                        digest = _hash_snapshot_file(
                            record.path, folder_root, archive, expected_size=record.size
                        )
                        if digest != record.sha256:
                            errors.append(f"{record.path}: SHA-256 mismatch.")
                        else:
                            verified += 1
                    except (OSError, KeyError, zipfile.BadZipFile) as error:
                        errors.append(f"{record.path}: {error}")
            finally:
                if archive is not None:
                    archive.close()
        except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as error:
            errors.append(str(error))
        return IntegrityResult(valid=not errors, verified_files=verified, errors=tuple(errors))

    def _restore(
        self,
        snapshot: Path,
        target: Path | None,
        *,
        selected_path: str | None = None,
        selected_folder_prefix: str | None = None,
        conflict_policy: ConflictPolicy,
        progress_callback: ProgressCallback | None,
        cancel_token: CancelToken | None,
    ) -> RestoreResult:
        started = time.monotonic()
        restored: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        bytes_restored = 0
        cancelled = False
        token = cancel_token or CancelToken()
        try:
            if conflict_policy not in ("overwrite", "skip", "keep_both"):
                raise ValueError(f"Unknown conflict policy: {conflict_policy}")
            if selected_path is not None:
                selected_path = _validate_relative_path(selected_path).as_posix()
            if selected_folder_prefix is not None:
                selected_folder_prefix = (
                    _validate_relative_path(selected_folder_prefix)
                    .as_posix()
                    .rstrip("/")
                    + "/"
                )
            snapshot = Path(snapshot).expanduser().resolve()
            records, folder_root, archive_path, source_root = _load_snapshot(
                snapshot, with_source=True
            )
            if target is None:
                if source_root is None:
                    raise ValueError(
                        "The snapshot manifest does not include an original source path."
                    )
                target_root = Path(source_root).expanduser().resolve()
            else:
                target_root = Path(target).expanduser().resolve()
            if snapshot.is_dir() and (
                target_root == snapshot or snapshot in target_root.parents
            ):
                raise ValueError("Restore target cannot be inside the snapshot.")
            if selected_path is not None:
                records = [record for record in records if record.path == selected_path]
                if not records:
                    raise ValueError(f"File is not present in the snapshot: {selected_path}")
            elif selected_folder_prefix is not None:
                records = [
                    record for record in records if record.path.startswith(selected_folder_prefix)
                ]
                if not records:
                    selected_folder = selected_folder_prefix.rstrip("/")
                    raise ValueError(f"Folder has no files in the snapshot: {selected_folder}")

            target_root.mkdir(parents=True, exist_ok=True)
            archive = (
                zipfile.ZipFile(archive_path, mode="r") if archive_path is not None else None
            )
            try:
                if archive is not None:
                    _validate_archive_entries(archive)
                for index, record in enumerate(records, start=1):
                    token.raise_if_cancelled()
                    try:
                        relative = _validate_relative_path(record.path)
                        output_path = _contained_target(target_root, relative)
                        output_path.parent.mkdir(parents=True, exist_ok=True)
                        output_path = _contained_target(target_root, relative)
                        if output_path.exists() and conflict_policy == "skip":
                            skipped.append(record.path)
                        else:
                            if conflict_policy == "keep_both":
                                output_path = _keep_both_path(output_path, target_root)
                            bytes_restored += self._restore_one(
                                record,
                                folder_root,
                                archive,
                                output_path,
                                token,
                            )
                            os.utime(output_path, (record.mtime, record.mtime))
                            restored.append(record.path)
                    except OperationCancelled:
                        raise
                    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
                        errors.append(f"{record.path}: {error}")
                        self.logger.warning("Could not restore %s: %s", record.path, error)
                    self._notify(
                        progress_callback,
                        Progress(record.path, index, len(records), "restore"),
                        errors,
                    )
            finally:
                if archive is not None:
                    archive.close()
        except OperationCancelled:
            cancelled = True
            self.logger.info("Restore cancelled for %s", snapshot)
        except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as error:
            errors.append(str(error))
            self.logger.exception("Restore failed for %s", snapshot)
        return RestoreResult(
            restored_files=tuple(restored),
            skipped_files=tuple(skipped),
            errors=tuple(errors),
            bytes_restored=bytes_restored,
            duration_seconds=time.monotonic() - started,
            cancelled=cancelled,
        )

    @staticmethod
    def _restore_one(
        record: FileRecord,
        folder_root: Path | None,
        archive: zipfile.ZipFile | None,
        output_path: Path,
        token: CancelToken,
    ) -> int:
        digest = hashlib.sha256()
        bytes_written = 0
        temporary = output_path.with_name(f".{output_path.name}.safesync-{uuid.uuid4().hex}.tmp")
        try:
            if folder_root is not None:
                input_path = _contained_target(folder_root, _validate_relative_path(record.path))
                source_handle = input_path.open("rb")
            elif archive is not None:
                source_handle = archive.open(record.path, mode="r")
            else:
                raise OSError("Snapshot contains no file data.")
            with source_handle, temporary.open("wb") as target_handle:
                while True:
                    token.raise_if_cancelled()
                    chunk = source_handle.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    target_handle.write(chunk)
                    digest.update(chunk)
                    bytes_written += len(chunk)
            if bytes_written != record.size:
                raise OSError("File size does not match the manifest.")
            if digest.hexdigest() != record.sha256:
                raise OSError("SHA-256 does not match the manifest.")
            os.replace(temporary, output_path)
            return bytes_written
        except (OSError, OperationCancelled):
            temporary.unlink(missing_ok=True)
            raise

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


def _validate_relative_path(value: str) -> PurePosixPath:
    """Reject absolute, traversal, and cross-platform separator paths."""
    if not value or "\\" in value:
        raise ValueError(f"Unsafe relative path: {value!r}")
    path = PurePosixPath(value)
    windows_path = PureWindowsPath(value)
    if (
        path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        raise ValueError(f"Unsafe relative path: {value!r}")
    return path


def _contained_target(root: Path, relative: PurePosixPath) -> Path:
    """Resolve a relative path and ensure it remains under its root."""
    root_resolved = root.resolve()
    candidate = root_resolved.joinpath(*relative.parts).resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise ValueError(f"Path escapes restore root: {relative.as_posix()}")
    return candidate


def _load_snapshot(
    snapshot: Path, *, with_source: bool = False
) -> tuple[list[FileRecord], Path | None, Path | None] | tuple[
    list[FileRecord], Path | None, Path | None, str | None
]:
    archive_path: Path | None = None
    if snapshot.is_file() and snapshot.suffix.lower() == ".zip":
        archive_path = snapshot
        manifest_path = None
        folder_root = None
        manifest: dict[str, object]
        with zipfile.ZipFile(archive_path, mode="r") as archive:
            _validate_archive_entries(archive)
            try:
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            except KeyError as error:
                raise ValueError("ZIP snapshot is missing manifest.json.") from error
    else:
        manifest_path = snapshot / "manifest.json"
        folder_root_candidate = snapshot / "files"
        folder_root = folder_root_candidate if folder_root_candidate.is_dir() else None
        archive_candidate = snapshot / "snapshot.zip"
        archive_path = archive_candidate if archive_candidate.is_file() else None
        if not manifest_path.is_file():
            raise ValueError(f"Snapshot manifest is missing: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Snapshot manifest must contain a JSON object.")
    raw_files = manifest.get("files")
    if not isinstance(raw_files, list):
        raise ValueError("Snapshot manifest has an invalid files list.")
    records: list[FileRecord] = []
    seen: set[str] = set()
    for raw_item in raw_files:
        if not isinstance(raw_item, dict):
            raise ValueError("Snapshot manifest contains an invalid file entry.")
        record = FileRecord(**raw_item)
        if (
            not isinstance(record.path, str)
            or not isinstance(record.size, int)
            or isinstance(record.size, bool)
            or not isinstance(record.mtime, (int, float))
            or isinstance(record.mtime, bool)
            or not math.isfinite(record.mtime)
            or not isinstance(record.mtime_ns, int)
            or isinstance(record.mtime_ns, bool)
            or not isinstance(record.sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", record.sha256) is None
        ):
            raise ValueError("Snapshot manifest contains invalid file metadata.")
        safe_path = _validate_relative_path(record.path).as_posix()
        if safe_path in seen:
            raise ValueError(f"Duplicate path in snapshot manifest: {safe_path}")
        if record.size < 0:
            raise ValueError(f"Invalid file metadata for {safe_path}.")
        seen.add(safe_path)
        records.append(record)
    if folder_root is None and archive_path is None:
        raise ValueError("Snapshot contains neither a files folder nor a ZIP archive.")
    if with_source:
        source = manifest.get("source")
        if source is not None and not isinstance(source, str):
            raise ValueError("Snapshot manifest has an invalid source path.")
        return records, folder_root, archive_path, source
    return records, folder_root, archive_path


def _validate_archive_entries(archive: zipfile.ZipFile) -> None:
    """Reject ZIP entries that are absolute, traversing, or ambiguously duplicated."""
    seen: set[str] = set()
    for info in archive.infolist():
        name = info.filename.rstrip("/")
        if name == "manifest.json":
            continue
        safe_path = _validate_relative_path(name).as_posix()
        if safe_path in seen:
            raise ValueError(f"Duplicate path in ZIP snapshot: {safe_path}")
        seen.add(safe_path)


def _hash_snapshot_file(
    relative_path: str,
    folder_root: Path | None,
    archive: zipfile.ZipFile | None,
    *,
    expected_size: int,
) -> str:
    safe_path = _validate_relative_path(relative_path)
    digest = hashlib.sha256()
    size = 0
    if folder_root is not None:
        source_handle = _contained_target(folder_root, safe_path).open("rb")
    elif archive is not None:
        source_handle = archive.open(safe_path.as_posix(), mode="r")
    else:
        raise OSError("Snapshot contains no file data.")
    with source_handle:
        while True:
            chunk = source_handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    if size != expected_size:
        raise OSError("File size does not match the manifest.")
    return digest.hexdigest()


def _keep_both_path(path: Path, root: Path) -> Path:
    """Choose a non-existing sibling path and keep it within the restore root."""
    candidate = path.with_name(f"{path.stem}.restored{path.suffix}")
    index = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}.restored_{index}{path.suffix}")
        index += 1
    relative = PurePosixPath(candidate.relative_to(root).as_posix())
    return _contained_target(root, relative)
