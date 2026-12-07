"""Headless-safe smoke test for the desktop page constructors."""

from __future__ import annotations

import time
import tkinter as tk

import pytest

from safesync.core.scheduler import Scheduler
from safesync.data.database import Database
from safesync.data.settings import SettingsStore
from safesync.services.app_service import AppService
from safesync.ui.app import SafeSyncApp
from safesync.ui import style


def test_all_views_construct_when_a_display_is_available(tmp_path) -> None:
    """Create each screen on a display, skipping only when Tk has no display."""
    database = Database(tmp_path / "safesync.db")
    service = AppService(
        database,
        SettingsStore(tmp_path / "settings.json"),
        scheduler=Scheduler(database, enable_real_time=False),
    )
    app = None
    try:
        app = SafeSyncApp(service, start_service=False)
    except tk.TclError as error:
        if "display" in str(error).lower():
            pytest.skip(f"No graphical display is available: {error}")
        raise
    try:
        app.withdraw()
        for name in ("dashboard", "jobs", "restore", "settings"):
            _wait_for_task(app)
            app.show_view(name)
            app.update_idletasks()
            assert app.current_view is not None
        assert hasattr(app.current_view, "log_folder_button")
        _wait_for_task(app)
        app.deiconify()
        app.update()
        settings_view = app.current_view
        assert settings_view is not None
        assert app.cycle_focus(app.nav_buttons["settings"], 1) == "break"
        app.update()
        focus_parent = app.focus_get()
        while (
            focus_parent is not None
            and focus_parent != settings_view.action_widgets[0]
        ):
            focus_parent = focus_parent.master
        assert focus_parent == settings_view.action_widgets[0]
        minimum = app.tk.call("wm", "minsize", app._w)
        assert tuple(map(int, minimum)) == (
            style.MIN_WINDOW_WIDTH,
            style.MIN_WINDOW_HEIGHT,
        )
    finally:
        app.destroy()
        service.shutdown()


def _wait_for_task(app: SafeSyncApp) -> None:
    deadline = time.monotonic() + 5
    while app._active_task is not None and time.monotonic() < deadline:
        app.update()
        time.sleep(0.01)
    assert app._active_task is None
