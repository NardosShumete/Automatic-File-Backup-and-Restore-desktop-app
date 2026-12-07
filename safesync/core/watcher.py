"""Debounced real-time source-folder change detection."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable, Sequence

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

ChangeCallback = Callable[[Path], None]


class _DebouncedHandler(FileSystemEventHandler):
    def __init__(
        self,
        callback: ChangeCallback,
        debounce_seconds: float,
        logger: logging.Logger,
    ) -> None:
        self.callback = callback
        self.debounce_seconds = debounce_seconds
        self.logger = logger
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._pending_path: Path | None = None
        self._stopped = False

    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        with self._lock:
            if self._stopped:
                return
            self._pending_path = Path(event.src_path)
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce_seconds, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def cancel(self) -> None:
        with self._lock:
            self._stopped = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._pending_path = None

    def _fire(self) -> None:
        with self._lock:
            changed_path = self._pending_path
            self._pending_path = None
            self._timer = None
        if changed_path is None:
            return
        try:
            self.callback(changed_path)
        except Exception:
            self.logger.exception("Real-time backup callback failed for %s", changed_path)


class FileWatcher:
    """Watch one or more source folders and emit debounced file changes."""

    def __init__(
        self,
        paths: Sequence[Path],
        callback: ChangeCallback,
        *,
        debounce_seconds: float = 1.0,
        logger: logging.Logger | None = None,
    ) -> None:
        """Create a stopped watcher for existing source directories."""
        if debounce_seconds < 0:
            raise ValueError("debounce_seconds cannot be negative.")
        if not paths:
            raise ValueError("At least one folder is required for file watching.")
        self.paths = tuple(Path(path).expanduser().resolve() for path in paths)
        self.callback = callback
        self.debounce_seconds = debounce_seconds
        self.logger = logger or logging.getLogger(__name__)
        self._observer: Observer | None = None
        self._handler: _DebouncedHandler | None = None

    @property
    def is_running(self) -> bool:
        """Return whether the underlying watchdog observer is active."""
        return self._observer is not None and self._observer.is_alive()

    def start(self) -> None:
        """Start monitoring all configured source folders."""
        if self.is_running:
            return
        if self._observer is not None:
            self.stop()
        missing = [path for path in self.paths if not path.is_dir()]
        if missing:
            raise FileNotFoundError(f"Watch folder does not exist: {missing[0]}")
        observer = Observer()
        handler = _DebouncedHandler(
            self.callback, self.debounce_seconds, self.logger
        )
        for path in self.paths:
            observer.schedule(handler, str(path), recursive=True)
        try:
            observer.start()
        except (OSError, RuntimeError):
            observer.stop()
            raise
        self._observer = observer
        self._handler = handler
        self.logger.info("Watching source folders: %s", self.paths)

    def stop(self, *, timeout: float = 5.0) -> None:
        """Stop observation and discard any pending debounced callback."""
        observer = self._observer
        handler = self._handler
        if handler is not None:
            handler.cancel()
        if observer is not None and observer.is_alive():
            observer.stop()
            observer.join(timeout=timeout)
            if observer.is_alive():
                raise TimeoutError("File watcher did not stop within the requested timeout.")
        self._observer = None
        self._handler = None
        self.logger.info("Stopped watching source folders: %s", self.paths)
