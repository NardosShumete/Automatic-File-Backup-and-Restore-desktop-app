"""Shared cancellation primitives for long-running core operations."""

from __future__ import annotations

from threading import Event


class OperationCancelled(Exception):
    """Raised when a caller cancels an ongoing operation."""


class CancelToken:
    """Thread-safe cancellation token for backup and restore operations."""

    def __init__(self) -> None:
        """Create an unset cancellation token."""
        self._event = Event()

    def cancel(self) -> None:
        """Request cancellation of the associated operation."""
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        """Return whether cancellation has been requested."""
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        """Raise :class:`OperationCancelled` if cancellation was requested."""
        if self.is_cancelled:
            raise OperationCancelled("Operation cancelled.")
