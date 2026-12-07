"""Shared fixtures for SafeSync tests."""

from pathlib import Path

import pytest

from safesync.data.database import Database


@pytest.fixture
def source_tree(tmp_path: Path) -> tuple[Path, Path]:
    """Create a small source tree and a separate backup destination."""
    source = tmp_path / "source"
    destination = tmp_path / "backups"
    (source / "documents").mkdir(parents=True)
    (source / "documents" / "notes.txt").write_text("first version", encoding="utf-8")
    (source / "image.bin").write_bytes(b"\x00\x01\x02")
    return source, destination


@pytest.fixture
def database(tmp_path: Path) -> Database:
    """Create an initialized SQLite database in the test temporary directory."""
    return Database(tmp_path / "safesync.db")
