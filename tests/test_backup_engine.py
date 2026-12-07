"""Tests for complete and incremental snapshots."""

import json
import os
from pathlib import Path

import pytest

import safesync.core.backup_engine as backup_module
from safesync.core.backup_engine import BackupEngine
from safesync.core.cancellation import CancelToken
from safesync.core.versioning import list_snapshots


def test_backup_creates_complete_snapshot_and_manifest(
    source_tree: tuple[Path, Path],
) -> None:
    """A first backup contains every file and manifest metadata."""
    source, destination = source_tree

    result = BackupEngine().backup(source, destination)

    assert result.snapshot_path is not None
    assert set(result.files_copied) == {"documents/notes.txt", "image.bin"}
    assert result.bytes_copied == len(b"first version") + 3
    manifest = json.loads((result.snapshot_path / "manifest.json").read_text())
    assert {item["path"] for item in manifest["files"]} == set(result.files_copied)
    assert all(len(item["sha256"]) == 64 for item in manifest["files"])
    assert not list(destination.glob(".tmp_*"))


def test_incremental_backup_hard_links_unchanged_files_and_copies_changes(
    source_tree: tuple[Path, Path],
) -> None:
    """Unchanged files reuse snapshot inodes while changed files are copied."""
    source, destination = source_tree
    first = BackupEngine().backup(source, destination)
    assert first.snapshot_path is not None
    old_image = first.snapshot_path / "files" / "image.bin"
    old_inode = old_image.stat().st_ino

    changed = source / "documents" / "notes.txt"
    changed.write_text("second version is longer", encoding="utf-8")
    os.utime(changed, None)
    second = BackupEngine().backup(source, destination)

    assert second.snapshot_path is not None
    assert second.files_linked == ("image.bin",)
    assert second.files_copied == ("documents/notes.txt",)
    assert (second.snapshot_path / "files" / "image.bin").stat().st_ino == old_inode
    assert (second.snapshot_path / "files" / "documents" / "notes.txt").read_text() == (
        "second version is longer"
    )


def test_hard_link_failure_falls_back_to_copy(
    source_tree: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A filesystem that refuses hard links still gets a complete snapshot."""
    source, destination = source_tree
    first = BackupEngine().backup(source, destination)
    assert first.snapshot_path is not None

    def reject_link(*args: object, **kwargs: object) -> None:
        raise OSError("hard links unavailable")

    monkeypatch.setattr(backup_module.os, "link", reject_link)
    result = BackupEngine().backup(source, destination)

    assert result.snapshot_path is not None
    assert len(result.files_copied) == 2
    assert not result.files_linked


def test_compressed_snapshot_is_a_full_zip_with_manifest(
    source_tree: tuple[Path, Path],
) -> None:
    """ZIP snapshots contain all files and a manifest as well as a sidecar."""
    source, destination = source_tree
    result = BackupEngine(compress=True).backup(source, destination)

    assert result.snapshot_path is not None
    archive_path = result.snapshot_path / "snapshot.zip"
    assert archive_path.is_file()
    import zipfile

    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == {
            "documents/notes.txt",
            "image.bin",
            "manifest.json",
        }


def test_retention_is_applied_after_successful_backup(
    source_tree: tuple[Path, Path],
) -> None:
    """The newest successful backup survives retention pruning."""
    source, destination = source_tree
    engine = BackupEngine(retention_count=1)

    first = engine.backup(source, destination)
    second = engine.backup(source, destination)

    assert first.snapshot_path is not None
    assert second.snapshot_path is not None
    assert not first.snapshot_path.exists()
    assert list_snapshots(destination) == [second.snapshot_path]


def test_unreadable_file_is_reported_and_other_files_are_backed_up(
    source_tree: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file-level read error skips that file without aborting the snapshot."""
    source, destination = source_tree
    original_hash = backup_module.sha256_file

    def fail_one(path: Path, cancel_token: CancelToken | None = None) -> str:
        if path.name == "notes.txt":
            raise PermissionError("access denied")
        return original_hash(path, cancel_token)

    monkeypatch.setattr(backup_module, "sha256_file", fail_one)
    result = BackupEngine().backup(source, destination)

    assert result.snapshot_path is not None
    assert result.skipped_files == ("documents/notes.txt",)
    assert result.files_copied == ("image.bin",)
    assert any("access denied" in error for error in result.errors)


def test_compressed_backup_skips_unreadable_file_without_zip_entry(
    source_tree: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unreadable ZIP inputs are skipped before any partial member is written."""
    source, destination = source_tree
    original_open = Path.open

    def fail_one(path: Path, *args: object, **kwargs: object):
        if path.name == "notes.txt" and args and args[0] == "rb":
            raise PermissionError("access denied")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_one)
    result = BackupEngine(compress=True).backup(source, destination)

    assert result.snapshot_path is not None
    assert result.skipped_files == ("documents/notes.txt",)
    import zipfile

    with zipfile.ZipFile(result.snapshot_path / "snapshot.zip") as archive:
        assert "documents/notes.txt" not in archive.namelist()
        assert "image.bin" in archive.namelist()


def test_snapshot_storage_failure_does_not_publish_partial_snapshot(
    source_tree: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ZIP output failure aborts the snapshot instead of being treated as skipped input."""
    source, destination = source_tree
    original_open = backup_module.zipfile.ZipFile.open

    def fail_write(archive: object, name: str, mode: str = "r", *args: object, **kwargs: object):
        if mode == "w":
            raise OSError("disk full")
        return original_open(archive, name, mode, *args, **kwargs)

    monkeypatch.setattr(backup_module.zipfile.ZipFile, "open", fail_write)
    result = BackupEngine(compress=True).backup(source, destination)

    assert result.snapshot_path is None
    assert any("disk full" in error for error in result.errors)
    assert not list(destination.glob(".tmp_*"))
    assert not list_snapshots(destination)


def test_destination_must_not_overlap_source(source_tree: tuple[Path, Path]) -> None:
    """Backup refuses destinations inside or above the source tree."""
    source, _ = source_tree

    nested = BackupEngine().backup(source, source / "backups")
    enclosing = BackupEngine().backup(source, source.parent)

    assert nested.snapshot_path is None
    assert enclosing.snapshot_path is None
    assert "inside the source" in nested.errors[0]
    assert "inside the destination" in enclosing.errors[0]


def test_cancelled_backup_does_not_publish_partial_snapshot(
    source_tree: tuple[Path, Path],
) -> None:
    """Cancellation removes its temporary folder and preserves completed history."""
    source, destination = source_tree
    token = CancelToken()

    def cancel_after_first_file(progress: object) -> None:
        token.cancel()

    result = BackupEngine().backup(
        source, destination, progress_callback=cancel_after_first_file, cancel_token=token
    )

    assert result.cancelled
    assert result.snapshot_path is None
    assert not list(destination.glob(".tmp_*"))
    assert not list_snapshots(destination)
