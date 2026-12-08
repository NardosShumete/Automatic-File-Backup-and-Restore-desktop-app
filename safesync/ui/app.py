"""SafeSync desktop window, navigation, and thread-safe task coordination."""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

import customtkinter as ctk
from tkinter import messagebox

from safesync.core.backup_engine import Progress, ProgressCallback
from safesync.core.cancellation import CancelToken
from safesync.services.app_service import AppService
from safesync.ui import style
from safesync.ui.components import ProgressPanel, bind_focus_ring, friendly_error

if TYPE_CHECKING:
    from safesync.ui.components import BaseView


@dataclass
class _ActiveTask:
    id: str
    label: str
    token: CancelToken
    on_complete: Callable[[Any], None]


class SafeSyncApp(ctk.CTk):
    """Main SafeSync window with a queue polled from Tk's main thread."""

    def __init__(
        self,
        service: AppService,
        *,
        start_service: bool = True,
        logger: logging.Logger | None = None,
    ) -> None:
        """Create the desktop shell and optionally start scheduled jobs."""
        self.service = service
        self.logger = logger or logging.getLogger(__name__)
        self._settings = service.get_settings()
        ctk.set_appearance_mode(self._settings.theme)
        super().__init__()
        self.title("SafeSync")
        self.geometry("1180x760")
        self.minsize(style.MIN_WINDOW_WIDTH, style.MIN_WINDOW_HEIGHT)
        style.configure_fonts(self)
        self.configure(fg_color=style.COLOR_APP_BACKGROUND)
        self.protocol("WM_DELETE_WINDOW", self._request_close)

        self._events: queue.Queue[tuple[str, str | None, object]] = queue.Queue()
        self._active_task: _ActiveTask | None = None
        self._closing = False
        self._shutdown_started = False
        self._poll_after_id: str | None = None
        self.current_view: BaseView | None = None
        self._current_view_name: str | None = None
        self._view_types: dict[str, type[BaseView]] = {}
        self._build_layout()
        self._register_views()
        if start_service:
            for error in self.service.start():
                self.logger.error("Startup scheduler issue: %s", error)
        self.show_view("dashboard")
        self._poll_after_id = self.after(80, self._poll_events)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        sidebar = ctk.CTkFrame(
            self,
            width=style.SIDEBAR_WIDTH,
            corner_radius=0,
            fg_color=style.COLOR_SIDEBAR,
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        ctk.CTkLabel(
            sidebar,
            text="SafeSync",
            font=style.FONT_TITLE,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).pack(
            anchor="w",
            padx=style.SPACE_MD,
            pady=(style.SPACE_LG, style.SPACE_XS),
        )
        ctk.CTkLabel(
            sidebar,
            text="Automatic backups",
            font=style.FONT_CAPTION,
            text_color=style.COLOR_TEXT_SECONDARY,
        ).pack(anchor="w", padx=style.SPACE_MD, pady=(0, style.SPACE_LG))
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.nav_icons: dict[str, tk.Canvas] = {}
        self.nav_rows: dict[str, ctk.CTkFrame] = {}
        for key, label in (
            ("dashboard", "Dashboard"),
            ("jobs", "Backup Jobs"),
            ("restore", "Restore"),
            ("settings", "Settings"),
        ):
            row = ctk.CTkFrame(sidebar, fg_color=style.COLOR_TRANSPARENT)
            row.pack(fill="x", padx=style.SPACE_SM, pady=style.SPACE_XS)
            icon = tk.Canvas(
                row,
                width=24,
                height=24,
                bg=style.color_for_mode(style.COLOR_SIDEBAR),
                borderwidth=0,
                highlightthickness=0,
            )
            icon.grid(row=0, column=0, padx=(style.SPACE_SM, style.SPACE_XS))
            button = ctk.CTkButton(
                row,
                text=label,
                command=lambda selected=key: self.show_view(selected),
                **style.button_style("navigation"),
            )
            button.grid(row=0, column=1, sticky="ew", padx=(0, style.SPACE_XS))
            row.grid_columnconfigure(1, weight=1)
            bind_focus_ring(button)
            button.bind(
                "<Enter>",
                lambda _event, selected=key: self._nav_hover(selected, True),
                add="+",
            )
            button.bind(
                "<Leave>",
                lambda _event, selected=key: self._nav_hover(selected, False),
                add="+",
            )
            icon.bind(
                "<Button-1>",
                lambda _event, selected=key: self.show_view(selected),
            )
            button.bind(
                "<Tab>",
                lambda _event, current=button: self.cycle_focus(current, 1),
                add="+",
            )
            button.bind(
                "<Shift-Tab>",
                lambda _event, current=button: self.cycle_focus(current, -1),
                add="+",
            )
            self.nav_buttons[key] = button
            self.nav_icons[key] = icon
            self.nav_rows[key] = row

        self.main_area = ctk.CTkFrame(
            self, corner_radius=0, fg_color=style.COLOR_APP_BACKGROUND
        )
        self.main_area.grid(row=0, column=1, sticky="nsew")
        self.main_area.grid_columnconfigure(0, weight=1)
        self.main_area.grid_rowconfigure(0, weight=1)
        self.content = ctk.CTkFrame(
            self.main_area, corner_radius=0, fg_color=style.COLOR_TRANSPARENT
        )
        self.content.grid(row=0, column=0, sticky="nsew")
        self.progress_panel = ProgressPanel(self.main_area, self)
        self.progress_panel.grid(
            row=1,
            column=0,
            sticky="ew",
            padx=style.SPACE_MD,
            pady=(0, style.SPACE_SM),
        )
        self.progress_panel.grid_remove()
        self._update_navigation(self._current_view_name)

    def _nav_hover(self, name: str, hovering: bool) -> None:
        button = self.nav_buttons[name]
        row = self.nav_rows[name]
        icon = self.nav_icons[name]
        if name == self._current_view_name:
            row_color = (
                style.COLOR_PRIMARY_HOVER if hovering else style.COLOR_PRIMARY
            )
            row.configure(fg_color=row_color)
            icon.configure(bg=style.color_for_mode(row_color))
            icon_color = (
                style.COLOR_TEXT_PRIMARY[0]
                if hovering and ctk.get_appearance_mode().lower() == "dark"
                else style.color_for_mode(style.COLOR_ON_PRIMARY)
            )
            _draw_navigation_icon(icon, name, icon_color)
            button.configure(
                text_color=(
                    style.COLOR_TEXT_PRIMARY[0]
                    if hovering and ctk.get_appearance_mode().lower() == "dark"
                    else style.COLOR_ON_PRIMARY
                )
            )
        else:
            row.configure(
                fg_color=style.COLOR_HOVER if hovering else style.COLOR_TRANSPARENT
            )
            icon.configure(
                bg=style.color_for_mode(
                    style.COLOR_HOVER if hovering else style.COLOR_SIDEBAR
                )
            )
            _draw_navigation_icon(
                icon,
                name,
                style.color_for_mode(style.COLOR_TEXT_PRIMARY if hovering else style.COLOR_TEXT_SECONDARY),
            )
            button.configure(
                fg_color=style.COLOR_HOVER if hovering else style.COLOR_TRANSPARENT,
                text_color=style.COLOR_TEXT_PRIMARY,
            )

    def _update_navigation(self, active_name: str | None) -> None:
        for key, button in self.nav_buttons.items():
            active = key == active_name
            self.nav_rows[key].configure(
                fg_color=style.COLOR_PRIMARY if active else style.COLOR_TRANSPARENT
            )
            style.apply_button_state_style(
                button, "primary" if active else "navigation"
            )
            icon = self.nav_icons[key]
            icon_background = style.COLOR_PRIMARY if active else style.COLOR_SIDEBAR
            icon.configure(bg=style.color_for_mode(icon_background))
            _draw_navigation_icon(
                icon,
                key,
                style.color_for_mode(
                    style.COLOR_ON_PRIMARY if active else style.COLOR_TEXT_SECONDARY
                ),
            )

    def _register_views(self) -> None:
        from safesync.ui.dashboard import DashboardView
        from safesync.ui.jobs_view import JobsView
        from safesync.ui.restore_view import RestoreView
        from safesync.ui.settings_view import SettingsView

        self._view_types = {
            "dashboard": DashboardView,
            "jobs": JobsView,
            "restore": RestoreView,
            "settings": SettingsView,
        }

    def show_view(self, name: str) -> None:
        """Replace the current content page with the requested screen."""
        if (
            name not in self._view_types
            or self._active_task is not None
            or self._closing
        ):
            return
        for child in self.content.winfo_children():
            child.destroy()
        view = self._view_types[name](self.content, self)
        self.current_view = view
        view.pack(fill="both", expand=True)
        for button in self.nav_buttons.values():
            style.set_button_state(button, "normal")
        self._update_navigation(name)
        self._current_view_name = name
        refresh = getattr(view, "refresh", None)
        if callable(refresh):
            refresh()
        self.after_idle(self._focus_first_available)

    def cycle_focus(self, current: tk.Misc, direction: int) -> str:
        """Move keyboard focus through navigation and visible page actions."""
        candidates: list[tk.Misc] = list(self.nav_buttons.values())
        if self.current_view is not None:
            candidates.extend(self.current_view.action_widgets)
        focusable = [
            widget
            for widget in candidates
            if widget.winfo_exists()
            and widget.cget("state") != "disabled"
            and widget.winfo_ismapped()
        ]
        if not focusable:
            return "break"
        try:
            index = focusable.index(current)
        except ValueError:
            index = -1 if direction > 0 else 0
        target = focusable[(index + direction) % len(focusable)]
        target.focus_set()
        return "break"

    def _focus_first_available(self) -> None:
        """Focus the first usable control on the current page after it loads."""
        if self.current_view is None:
            return
        candidates = [
            *self.current_view.action_widgets,
            *self.nav_buttons.values(),
        ]
        for widget in candidates:
            if (
                widget.winfo_exists()
                and widget.cget("state") != "disabled"
                and widget.winfo_ismapped()
            ):
                widget.focus_set()
                return

    def run_task(
        self,
        label: str,
        operation: Callable[[ProgressCallback, CancelToken], Any],
        on_complete: Callable[[Any], None],
    ) -> None:
        """Run work in a worker and dispatch all UI updates through the event queue."""
        if self._active_task is not None or self._closing:
            return
        task = _ActiveTask(uuid.uuid4().hex, label, CancelToken(), on_complete)
        self._active_task = task
        if self.current_view is not None:
            self.current_view.set_busy(True)
        for button in self.nav_buttons.values():
            style.set_button_state(button, "disabled")
        self.progress_panel.begin(label)
        event_queue = self._events
        logger = self.logger
        task_id = task.id

        def progress_callback(progress: Progress) -> None:
            event_queue.put(("progress", task_id, progress))

        def worker() -> None:
            try:
                result = operation(progress_callback, task.token)
            except Exception as error:
                logger.exception("Background task failed: %s", label)
                event_queue.put(("error", task_id, error))
            else:
                event_queue.put(("complete", task_id, result))

        threading.Thread(
            target=worker,
            name=f"SafeSync-{label.replace(' ', '-')}",
            daemon=True,
        ).start()

    def cancel_current_task(self) -> None:
        """Cancel the active operation without touching UI state from a worker."""
        if self._active_task is None:
            cancelled = self.service.cancel_all_backups()
            if cancelled:
                self.progress_panel.title.configure(text="Cancellation requested...")
            return
        self._active_task.token.cancel()
        self.progress_panel.title.configure(text="Cancellation requested...")
        style.set_button_state(self.progress_panel.cancel_button, "disabled")

    def _poll_events(self) -> None:
        while True:
            try:
                event, task_id, payload = self._events.get_nowait()
            except queue.Empty:
                break
            if event == "progress":
                if self._active_task is not None and task_id == self._active_task.id:
                    if isinstance(payload, Progress):
                        self.progress_panel.update_progress(payload)
            elif event in ("complete", "error"):
                self._finish_task(event, task_id, payload)
            elif event == "shutdown_done":
                self._destroy_window()
                return
            elif event == "shutdown_error":
                self._shutdown_failed(payload)
        if not self._closing:
            self._poll_after_id = self.after(80, self._poll_events)
        elif self._active_task is None and not self._shutdown_started:
            self._start_shutdown()
        else:
            self._poll_after_id = self.after(80, self._poll_events)

    def _finish_task(self, event: str, task_id: str | None, payload: object) -> None:
        task = self._active_task
        if task is None or task.id != task_id:
            return
        self._active_task = None
        self.progress_panel.finish()
        if self.current_view is not None:
            self.current_view.set_busy(self._closing)
        if not self._closing:
            for button in self.nav_buttons.values():
                style.set_button_state(button, "normal")
            try:
                if event == "complete":
                    task.on_complete(payload)
                else:
                    self._show_error(payload)
            except Exception:
                self.logger.exception("Could not update the interface after %s", task.label)
                messagebox.showerror(
                    "SafeSync",
                    "The operation finished, but the screen could not be refreshed. "
                    "Open the log for details.",
                    parent=self,
                )
            self.after_idle(self._focus_first_available)
        if self._closing:
            self._start_shutdown()

    def _show_error(self, payload: object) -> None:
        error = payload if isinstance(payload, Exception) else RuntimeError(str(payload))
        messagebox.showerror("Could not complete", friendly_error(error), parent=self)

    def _request_close(self) -> None:
        if self._closing:
            return
        busy = self._active_task is not None or self.service.has_running_backups
        if busy:
            choice = messagebox.askyesnocancel(
                "Backup in progress",
                "A backup or restore is running.\n\n"
                "Yes: wait for it to finish\n"
                "No: cancel it and then exit\n"
                "Cancel: keep SafeSync open",
                parent=self,
            )
            if choice is None:
                return
            self._closing = True
            if self.current_view is not None:
                self.current_view.set_busy(True)
            for button in self.nav_buttons.values():
                style.set_button_state(button, "disabled")
            if choice is False:
                if self._active_task is not None:
                    self._active_task.token.cancel()
                self.service.cancel_all_backups()
                self.progress_panel.title.configure(text="Cancelling before shutdown...")
                self.progress_panel.grid()
            elif self._active_task is None:
                self.progress_panel.begin("Waiting for background backups to finish")
        else:
            self._closing = True
            if self.current_view is not None:
                self.current_view.set_busy(True)
        if self._active_task is None:
            self._start_shutdown()

    def _start_shutdown(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        service = self.service
        logger = self.logger
        event_queue = self._events

        def worker() -> None:
            try:
                service.shutdown(wait=True)
            except Exception as error:
                logger.exception("SafeSync could not shut down cleanly")
                event_queue.put(("shutdown_error", None, error))
            else:
                event_queue.put(("shutdown_done", None, None))

        threading.Thread(target=worker, name="SafeSync-shutdown", daemon=True).start()

    def _shutdown_failed(self, payload: object) -> None:
        error = payload if isinstance(payload, Exception) else RuntimeError(str(payload))
        self._shutdown_started = False
        self._closing = False
        self.progress_panel.finish()
        if self.current_view is not None:
            self.current_view.set_busy(False)
        for button in self.nav_buttons.values():
            style.set_button_state(button, "normal")
        messagebox.showerror(
            "SafeSync is still running",
            "SafeSync couldn't stop a background service cleanly. "
            f"{friendly_error(error)}",
            parent=self,
        )

    def _destroy_window(self) -> None:
        if self._poll_after_id is not None:
            self.after_cancel(self._poll_after_id)
        self.destroy()


def _draw_navigation_icon(canvas: tk.Canvas, name: str, color: str) -> None:
    canvas.delete("all")
    if name == "dashboard":
        for x, y in ((4, 4), (13, 4), (4, 13), (13, 13)):
            canvas.create_rectangle(x, y, x + 6, y + 6, outline=color, width=2)
    elif name == "jobs":
        canvas.create_polygon(
            3, 7, 9, 7, 11, 9, 21, 9, 21, 19, 3, 19,
            outline=color,
            fill=style.COLOR_NONE,
            width=2,
        )
        canvas.create_line(3, 7, 3, 5, 9, 5, 11, 7, fill=color, width=2)
    elif name == "restore":
        canvas.create_arc(4, 4, 20, 20, start=35, extent=285, style=tk.ARC, outline=color, width=2)
        canvas.create_line(16, 3, 21, 4, 20, 9, fill=color, width=2)
        canvas.create_line(20, 4, 16, 8, fill=color, width=2)
    else:
        canvas.create_oval(8, 8, 16, 16, outline=color, width=2)
        for x1, y1, x2, y2 in (
            (12, 3, 12, 7),
            (12, 17, 12, 21),
            (3, 12, 7, 12),
            (17, 12, 21, 12),
            (5, 5, 8, 8),
            (16, 16, 19, 19),
            (16, 8, 19, 5),
            (5, 19, 8, 16),
        ):
            canvas.create_line(x1, y1, x2, y2, fill=color, width=2)
