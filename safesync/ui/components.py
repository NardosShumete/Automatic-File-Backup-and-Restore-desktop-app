"""Reusable widgets and user-facing error formatting."""

from __future__ import annotations

import errno
import re
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING, Callable

import customtkinter as ctk

from safesync.core.backup_engine import Progress
from safesync.ui import style

if TYPE_CHECKING:
    from safesync.ui.app import SafeSyncApp


class BaseView(ctk.CTkFrame):
    """Base page with consistent spacing and task-aware action controls."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create a page and initialize its busy-state action list."""
        super().__init__(parent, fg_color=style.COLOR_TRANSPARENT)
        self.app = app
        self._action_states: dict[tk.Misc, str] = {}
        self._action_widgets: list[tk.Misc] = []
        self._busy = False
        self.grid_columnconfigure(0, weight=1)

    def register_action(self, widget: tk.Misc) -> None:
        """Register a button or input that should be disabled during a task."""
        if widget in self._action_states:
            return
        self._action_states[widget] = str(widget.cget("state"))
        self._action_widgets.append(widget)
        bind_focus_ring(widget)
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

    def unregister_action(self, widget: tk.Misc) -> None:
        self._action_states.pop(widget, None)
        if widget in self._action_widgets:
            self._action_widgets.remove(widget)

    def set_action_state(self, widget: tk.Misc, state: str) -> None:
        """Set an action's idle state while respecting the current busy state."""
        self._action_states[widget] = state
        next_state = "disabled" if self._busy else state
        if isinstance(widget, ctk.CTkButton):
            style.set_button_state(widget, next_state)
        else:
            widget.configure(state=next_state)

    def set_busy(self, busy: bool) -> None:
        """Enable or disable registered actions while background work runs."""
        self._busy = busy
        for widget, state in tuple(self._action_states.items()):
            if not widget.winfo_exists():
                self.unregister_action(widget)
                continue
            next_state = "disabled" if busy else state
            if isinstance(widget, ctk.CTkButton):
                style.set_button_state(widget, next_state)
            else:
                widget.configure(state=next_state)

    @property
    def action_widgets(self) -> tuple[tk.Misc, ...]:
        """Return interactive controls in their page's keyboard order."""
        return tuple(self._action_widgets)


class PageHeader(ctk.CTkFrame):
    """Consistent title and subtitle section."""

    def __init__(self, parent: tk.Misc, title: str, subtitle: str) -> None:
        """Render a page heading."""
        super().__init__(parent, fg_color=style.COLOR_TRANSPARENT)
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self,
            text=title,
            font=style.FONT_TITLE,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(
            self,
            text=subtitle,
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_SECONDARY,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(style.SPACE_XS, 0))


class EmptyState(ctk.CTkFrame):
    """Compact list placeholder with an obvious next action."""

    def __init__(
        self,
        parent: tk.Misc,
        message: str,
        action: str,
        command: Callable[[], None],
        owner: BaseView,
    ) -> None:
        super().__init__(parent, fg_color=style.COLOR_TRANSPARENT)
        self.owner = owner
        ctk.CTkLabel(
            self,
            text=message,
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_SECONDARY,
            justify="left",
            wraplength=480,
        ).pack(anchor="w", padx=style.SPACE_SM, pady=(style.SPACE_SM, style.SPACE_XS))
        self.action_button = ctk.CTkButton(
            self,
            text=action,
            command=command,
            **style.button_style("secondary"),
        )
        style.apply_button_state_style(self.action_button, "secondary")
        self.action_button.pack(anchor="w", padx=style.SPACE_SM, pady=(0, style.SPACE_SM))
        owner.register_action(self.action_button)
        self.bind("<Destroy>", self._unregister_action, add="+")

    def _unregister_action(self, event: tk.Event) -> None:
        if event.widget is self:
            self.owner.unregister_action(self.action_button)

    def destroy(self) -> None:
        self.owner.unregister_action(self.action_button)
        super().destroy()


def bind_focus_ring(widget: tk.Misc) -> None:
    """Show a high-contrast border while a keyboard action has focus."""
    try:
        original_width = widget.cget("border_width")
        original_color = widget.cget("border_color")
    except ValueError:
        original_fill = widget.cget("fg_color")
        original_text = widget.cget("text_color")
        original_button = widget.cget("button_color")

        def focus_in(_event: tk.Event) -> None:
            widget.configure(
                fg_color=style.COLOR_PRIMARY,
                text_color=style.COLOR_ON_PRIMARY,
                button_color=style.COLOR_PRIMARY,
            )

        def focus_out(_event: tk.Event) -> None:
            widget.configure(
                fg_color=original_fill,
                text_color=original_text,
                button_color=original_button,
            )

        widget.bind("<FocusIn>", focus_in, add="+")
        widget.bind("<FocusOut>", focus_out, add="+")
        return

    def focus_in(_event: tk.Event) -> None:
        widget.configure(border_width=2, border_color=style.COLOR_FOCUS)

    def focus_out(_event: tk.Event) -> None:
        widget.configure(border_width=original_width, border_color=original_color)

    widget.bind("<FocusIn>", focus_in, add="+")
    widget.bind("<FocusOut>", focus_out, add="+")


class ProgressPanel(ctk.CTkFrame):
    """Shared progress display with a cancellation action."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create a hidden progress panel."""
        super().__init__(parent, **style.CARD_STYLE)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.title = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_PRIMARY,
        )
        self.title.grid(
            row=0, column=0, sticky="ew", padx=style.CARD_PADDING, pady=(style.SPACE_SM, 0)
        )
        self.current_file = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            font=style.FONT_CAPTION,
            text_color=style.COLOR_TEXT_SECONDARY,
        )
        self.current_file.grid(
            row=1, column=0, sticky="ew", padx=style.CARD_PADDING, pady=(0, style.SPACE_XS)
        )
        self.progress = ctk.CTkProgressBar(
            self,
            mode="determinate",
            fg_color=style.COLOR_BORDER,
            progress_color=style.COLOR_PRIMARY,
            border_color=style.COLOR_BORDER,
            corner_radius=style.RADIUS_CONTROL,
        )
        self.progress.grid(
            row=0, column=1, rowspan=2, sticky="ew", padx=style.SPACE_SM
        )
        self.progress.set(0)
        self.cancel_button = ctk.CTkButton(
            self,
            text="Cancel",
            command=app.cancel_current_task,
            **style.button_style("danger"),
        )
        style.apply_button_state_style(self.cancel_button, "danger")
        self.cancel_button.grid(
            row=0, column=2, rowspan=2, padx=(0, style.SPACE_SM)
        )

    def begin(self, label: str) -> None:
        """Show the progress panel for a newly started operation."""
        self.title.configure(text=label)
        self.current_file.configure(text="Preparing...")
        self.progress.set(0)
        style.set_button_state(self.cancel_button, "normal")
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
