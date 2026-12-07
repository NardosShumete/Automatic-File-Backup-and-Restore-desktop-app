"""Tests for watchdog debounce behavior."""

import logging
from pathlib import Path
from threading import Event

from watchdog.events import FileSystemEvent

from safesync.core.watcher import FileWatcher, _DebouncedHandler


def test_debounce_emits_one_latest_file_change(tmp_path: Path) -> None:
    """A burst of file events collapses into one callback after the quiet period."""
    received: list[Path] = []
    completed = Event()

    def on_change(path: Path) -> None:
        received.append(path)
        completed.set()

    handler = _DebouncedHandler(
        callback=on_change,
        debounce_seconds=0.05,
        logger=logging.getLogger(__name__),
    )

    handler.on_any_event(FileSystemEvent(str(tmp_path / "first.txt")))
    handler.on_any_event(FileSystemEvent(str(tmp_path / "last.txt")))

    assert completed.wait(2)
    handler.cancel()
    assert received == [tmp_path / "last.txt"]


def test_file_watcher_observes_source_changes(tmp_path: Path) -> None:
    """The watchdog observer delivers a debounced event from a watched folder."""
    received: list[Path] = []
    completed = Event()

    def on_change(path: Path) -> None:
        received.append(path)
        completed.set()

    watcher = FileWatcher([tmp_path], on_change, debounce_seconds=0.1)
    watcher.start()
    try:
        changed = tmp_path / "created.txt"
        changed.write_text("changed", encoding="utf-8")
        assert completed.wait(5)
    finally:
        watcher.stop()

    assert received == [tmp_path / "created.txt"]
