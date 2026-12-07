"""Reusable widgets and user-facing error formatting."""

from __future__ import annotations

import errno
import re
import sqlite3
import tkinter as tk
from tkinter import filedialog
from typing import TYPE_CHECKING

import customtkinter as ctk

from safesync.core.backup_engine import Progress
from safesync.ui import style

if TYPE_CHECKING:
    from safesync.ui.app import SafeSyncApp


class BaseView(ctk.CTkFrame):
    """Base page with consistent spacing and task-aware action controls."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create a page and initialize its busy-state action list."""
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self._action_states: dict[tk.Misc, str] = {}
        self._action_widgets: list[tk.Misc] = []
        self._busy = False
        self.grid_columnconfigure(0, weight=1)

    def register_action(self, widget: tk.Misc) -> None:
        """Register a button or input that should be disabled during a task."""
        self._action_states[widget] = str(widget.cget("state"))
        self._action_widgets.append(widget)
        widget.bind(
            "<Tab>",
            lambda _event, current=widget: self.app.cycle_focus(current, 1),
            add="+",
        )
        widget.bind(
            "<Shift-Tab>",
            lambda _event, current=widget: self.app.cycle_focus(current, -1),
            add="+",
        )

    def set_action_state(self, widget: tk.Misc, state: str) -> None:
        """Set an action's idle state while respecting the current busy state."""
        self._action_states[widget] = state
        widget.configure(state="disabled" if self._busy else state)

    def set_busy(self, busy: bool) -> None:
        """Enable or disable registered actions while background work runs."""
        self._busy = busy
        for widget, state in tuple(self._action_states.items()):
            widget.configure(state="disabled" if busy else state)

    @property
    def action_widgets(self) -> tuple[tk.Misc, ...]:
        """Return interactive controls in their page's keyboard order."""
        return tuple(self._action_widgets)


class PageHeader(ctk.CTkFrame):
    """Consistent title and subtitle section."""

    def __init__(self, parent: tk.Misc, title: str, subtitle: str) -> None:
        """Render a page heading."""
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text=title, font=style.FONT_TITLE).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(
            self,
            text=subtitle,
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_MUTED,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(5, 0))


class ProgressPanel(ctk.CTkFrame):
    """Shared progress display with a cancellation action."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create a hidden progress panel."""
        super().__init__(parent, corner_radius=12)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.title = ctk.CTkLabel(self, text="", anchor="w", font=style.FONT_BODY)
        self.title.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 0))
        self.current_file = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            font=style.FONT_SMALL,
            text_color=style.COLOR_TEXT_MUTED,
        )
        self.current_file.grid(row=1, column=0, sticky="ew", padx=14, pady=(2, 8))
        self.progress = ctk.CTkProgressBar(self, mode="determinate")
        self.progress.grid(row=0, column=1, rowspan=2, sticky="ew", padx=12)
        self.progress.set(0)
        self.cancel_button = ctk.CTkButton(
            self,
            text="Cancel",
            width=84,
            fg_color=style.COLOR_DANGER,
            hover_color="#B93A3A",
            command=app.cancel_current_task,
        )
        self.cancel_button.grid(row=0, column=2, rowspan=2, padx=(0, 12))

    def begin(self, label: str) -> None:
        """Show the progress panel for a newly started operation."""
        self.title.configure(text=label)
        self.current_file.configure(text="Preparing…")
        self.progress.set(0)
        self.cancel_button.configure(state="normal")
        self.grid()

    def update_progress(self, progress: Progress) -> None:
        """Render a progress event on the Tk main thread."""
        self.current_file.configure(text=f"Current file: {progress.current_file}")
        if progress.total_files > 0:
            self.progress.set(progress.completed_files / progress.total_files)

    def finish(self) -> None:
        """Hide the progress panel after an operation completes."""
        self.grid_remove()
        self.progress.set(0)


def friendly_error(error: Exception) -> str:
    """Convert low-level errors into plain-English guidance."""
    winerror = getattr(error, "winerror", None)
    error_number = getattr(error, "errno", None)
    message = str(error).lower()
    if isinstance(error, OSError):
        if (
            error_number in _UNAVAILABLE_DEVICE_ERRNOS
            or winerror in _UNAVAILABLE_DEVICE_WINERRORS
            or "device is not ready" in message
            or "network location cannot be reached" in message
        ):
            return (
                "The backup drive is unavailable. Reconnect it or choose another "
                "destination, then try again."
            )
        if (
            error_number == errno.ENOSPC
            or winerror == 112
            or "no space left on device" in message
            or "disk or database is full" in message
        ):
            return (
                "A drive is full. Free up space or choose another destination, "
                "then try again."
            )
        if (
            error_number in _LOCKED_FILE_ERRNOS
            or winerror in (32, 33)
            or "being used by another process" in message
        ):
            return (
                "A file is in use by another app. Close the app using it and "
                "run the backup or restore again."
            )
        if (
            isinstance(error, PermissionError)
            or error_number in (errno.EACCES, errno.EPERM)
            or winerror == 5
        ):
            return (
                "SafeSync can't access that file or folder. Check its permissions "
                "and close any app holding it, then try again."
            )
        if isinstance(error, FileNotFoundError) or error_number == errno.ENOENT:
            return (
                "A source folder or backup location can't be found. Check the path "
                "and reconnect any external drive, then try again."
            )
    if isinstance(error, sqlite3.Error):
        if "full" in message:
            return "A drive is full. Free up space on the system drive, then try again."
        if "locked" in message:
            return "SafeSync's history is busy. Close other SafeSync windows and retry."
        return (
            "SafeSync couldn't save its history. Check app-data folder permissions "
            "and available disk space, then try again."
        )
    if isinstance(error, OSError):
        return (
            "SafeSync couldn't read or write a file. Check that the source and "
            "backup drive are connected and writable, then try again."
        )
    if isinstance(error, ValueError):
        return str(error)
    return "SafeSync couldn't complete that action. The details were written to the log."


_UNAVAILABLE_DEVICE_ERRNOS = {
    errno.ENODEV,
    errno.ENXIO,
    getattr(errno, "ESTALE", -1),
}
_UNAVAILABLE_DEVICE_WINERRORS = {3, 21, 53, 64, 67, 1112, 1167, 1231}
_LOCKED_FILE_ERRNOS = {
    errno.EBUSY,
    getattr(errno, "ETXTBSY", -1),
}


def friendly_error_message(message: str) -> str:
    """Map a backup or restore error string to safe, actionable UI guidance."""
    lowered = message.lower()
    if any(
        phrase in lowered
        for phrase in (
            "device is not ready",
            "no such device",
            "network location cannot be reached",
            "device is not connected",
        )
    ) or re.search(
        r"\bwinerror\s+(?:3|21|53|64|67|1112|1167|1231)\b",
        lowered,
    ):
        return (
            "The backup drive is unavailable. Reconnect it or choose another "
            "destination, then try again."
        )
    if any(
        phrase in lowered
        for phrase in (
            "no space left on device",
            "disk full",
            "not enough space",
        )
    ) or re.search(r"\bwinerror\s+112\b", lowered):
        return (
            "A drive is full. Free up space or choose another destination, "
            "then try again."
        )
    if any(
        phrase in lowered
        for phrase in (
            "permission denied",
            "access is denied",
        )
    ) or re.search(r"\bwinerror\s+5\b", lowered):
        return (
            "SafeSync can't access that file or folder. Check its permissions "
            "and close any app holding it, then try again."
        )
    if any(
        phrase in lowered
        for phrase in (
            "being used by another process",
            "resource busy",
            "text file busy",
        )
    ) or re.search(r"\bwinerror\s+(?:32|33)\b", lowered):
        return (
            "A file is in use by another app. Close the app using it and "
            "run the backup or restore again."
        )
    if any(
        phrase in lowered
        for phrase in (
            "no such file or directory",
            "cannot find the path",
            "cannot find the file",
            "file not found",
            "path not found",
        )
    ):
        return (
            "A source folder or backup location can't be found. Check the path "
            "and reconnect any external drive, then try again."
        )
    return (
        "Some files could not be backed up or restored. Check the log for details, "
        "then verify the source and backup drive before retrying."
    )


def format_bytes(size: int) -> str:
    """Format a byte count for a compact dashboard label."""
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(size)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def select_directory(parent: tk.Misc, title: str) -> Path | None:
    """Show a folder picker and return its selected path."""
    selected = filedialog.askdirectory(parent=parent, title=title)
    return Path(selected) if selected else None
