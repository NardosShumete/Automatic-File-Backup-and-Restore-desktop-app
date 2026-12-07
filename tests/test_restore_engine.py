"""Tests for restore policies and snapshot verification."""

import json
import zipfile
from pathlib import Path

from safesync.core.backup_engine import BackupEngine
from safesync.core.restore_engine import RestoreEngine


def test_restore_file_skip_overwrite_and_keep_both(
    source_tree: tuple[Path, Path], tmp_path: Path
) -> None:
    """Restore conflict policies are explicit and produce the expected files."""
    source, destination = source_tree
    backup = BackupEngine().backup(source, destination)
    assert backup.snapshot_path is not None
    engine = RestoreEngine()
    target = tmp_path / "restored"
    target.mkdir()
    existing = target / "image.bin"
    existing.write_bytes(b"newer local contents")

    skipped = engine.restore_file(backup.snapshot_path, "image.bin", target)
    kept = engine.restore_file(
        backup.snapshot_path, "image.bin", target, conflict_policy="keep_both"
    )
    overwritten = engine.restore_file(
        backup.snapshot_path, "image.bin", target, conflict_policy="overwrite"
    )

    assert skipped.skipped_files == ("image.bin",)
    assert existing.read_bytes() == b"\x00\x01\x02"
    assert kept.restored_files == ("image.bin",)
    assert (target / "image.restored.bin").read_bytes() == b"\x00\x01\x02"
    assert overwritten.restored_files == ("image.bin",)


def test_restore_folder_and_whole_snapshot(
    source_tree: tuple[Path, Path], tmp_path: Path
) -> None:
    """Folder and whole-snapshot restoration preserve relative paths."""
    source, destination = source_tree
    backup = BackupEngine().backup(source, destination)
    assert backup.snapshot_path is not None
    engine = RestoreEngine()

    folder_target = tmp_path / "folder-restore"
    folder_result = engine.restore_folder(
        backup.snapshot_path, "documents", folder_target
    )
    whole_target = tmp_path / "whole-restore"
    whole_result = engine.restore_snapshot(backup.snapshot_path, whole_target)

    assert folder_result.restored_files == ("documents/notes.txt",)
    assert (folder_target / "documents" / "notes.txt").read_text() == "first version"
    assert set(whole_result.restored_files) == {"documents/notes.txt", "image.bin"}


def test_restore_rejects_path_traversal(
    source_tree: tuple[Path, Path], tmp_path: Path
) -> None:
    """Traversal in a requested path or manifest is rejected."""
    source, destination = source_tree
    backup = BackupEngine().backup(source, destination)
    assert backup.snapshot_path is not None
    engine = RestoreEngine()

    requested = engine.restore_file(backup.snapshot_path, "../outside.txt", tmp_path)
    manifest_path = backup.snapshot_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][0]["path"] = "../outside.txt"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    manifest_result = engine.restore_snapshot(backup.snapshot_path, tmp_path / "restore")

    assert requested.errors
    assert "Unsafe relative path" in requested.errors[0]
    assert manifest_result.errors
    assert not (tmp_path / "outside.txt").exists()


def test_restore_and_verify_compressed_snapshot(
    source_tree: tuple[Path, Path], tmp_path: Path
) -> None:
    """ZIP snapshots are verified and restored with the same path rules."""
    source, destination = source_tree
    backup = BackupEngine(compress=True).backup(source, destination)
    assert backup.snapshot_path is not None
    engine = RestoreEngine()

    integrity = engine.verify_snapshot(backup.snapshot_path)
    restored = engine.restore_snapshot(backup.snapshot_path, tmp_path / "zip-restore")

    assert integrity.valid
    assert integrity.verified_files == 2
    assert set(restored.restored_files) == {"documents/notes.txt", "image.bin"}


def test_verify_detects_snapshot_corruption(
    source_tree: tuple[Path, Path],
) -> None:
    """Integrity verification reports modified snapshot content."""
    source, destination = source_tree
    backup = BackupEngine().backup(source, destination)
    assert backup.snapshot_path is not None
    (backup.snapshot_path / "files" / "image.bin").write_bytes(b"xyz")

    integrity = RestoreEngine().verify_snapshot(backup.snapshot_path)

    assert not integrity.valid
    assert any("SHA-256 mismatch" in error for error in integrity.errors)


def test_zip_path_traversal_is_rejected(
    source_tree: tuple[Path, Path], tmp_path: Path
) -> None:
    """ZIP members that can escape the target are refused before extraction."""
    source, destination = source_tree
    backup = BackupEngine(compress=True).backup(source, destination)
    assert backup.snapshot_path is not None
    archive_path = backup.snapshot_path / "snapshot.zip"
    with zipfile.ZipFile(archive_path, mode="a") as archive:
        archive.writestr("../outside.txt", "unsafe")

    result = RestoreEngine().restore_snapshot(
        backup.snapshot_path, tmp_path / "zip-target"
    )

    assert result.errors
    assert "Unsafe relative path" in result.errors[0]
    assert not (tmp_path / "outside.txt").exists()
