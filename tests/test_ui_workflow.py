"""Display-aware test of a complete backup and restore flow through the UI."""

from __future__ import annotations

import time
import tkinter as tk

import pytest

from safesync.core.scheduler import Scheduler
from safesync.data.database import Database
from safesync.data.settings import Settings, SettingsStore
from safesync.services.app_service import AppService
from safesync.ui.app import SafeSyncApp
from safesync.ui.dashboard import DashboardView
from safesync.ui.jobs_view import JobsView
from safesync.ui.restore_view import RestoreView
from safesync.ui.settings_view import SettingsView


def test_ui_backup_incremental_restore_and_settings(tmp_path) -> None:
    """Create a job, back up twice, restore an older copy, and save settings."""
    source = tmp_path / "source"
    source.mkdir()
    file_path = source / "notes.txt"
    file_path.write_text("first version", encoding="utf-8")
    destination = tmp_path / "backups"
    database = Database(tmp_path / "safesync.db")
    service = AppService(
        database,
        SettingsStore(tmp_path / "settings.json"),
        scheduler=Scheduler(database, enable_real_time=False),
    )
    try:
        app = SafeSyncApp(service, start_service=False)
    except tk.TclError as error:
        service.shutdown()
        if "display" in str(error).lower():
            pytest.skip(f"No graphical display is available: {error}")
        raise

    try:
        app.withdraw()
        _wait_for_task(app)
        app.show_view("jobs")
        _wait_for_task(app)
        jobs_view = app.current_view
        assert isinstance(jobs_view, JobsView)
        jobs_view.name_entry.insert(0, "Documents")
        jobs_view._source_paths = [source]
        jobs_view._update_source_summary()
        jobs_view.destination_entry.insert(0, str(destination))
        jobs_view.save_button.invoke()
        _wait_for_task(app)
        job = service.list_jobs()[0]

        app.show_view("dashboard")
        _wait_for_task(app)
        dashboard = app.current_view
        assert isinstance(dashboard, DashboardView)
        dashboard.backup_button.invoke()
        _wait_for_task(app)
        first_snapshot = service.get_snapshots(job.id)[0]
        first_copy = first_snapshot.snapshot_path / "files" / "notes.txt"
        assert first_copy.read_text(encoding="utf-8") == "first version"

        file_path.write_text("second version", encoding="utf-8")
        dashboard.backup_button.invoke()
        _wait_for_task(app)
        snapshots = service.get_snapshots(job.id)
        assert len(snapshots) == 2
        assert snapshots[0].snapshot_path is not None
        assert (snapshots[0].snapshot_path / "files" / "notes.txt").read_text(
            encoding="utf-8"
        ) == "second version"

        app.show_view("restore")
        _wait_for_task(app)
        restore_view = app.current_view
        assert isinstance(restore_view, RestoreView)
        older_label = next(
            label
            for label, snapshot in restore_view._snapshots.items()
            if snapshot.id == first_snapshot.id
        )
        restore_view.snapshot_menu.set(older_label)
        restore_view._snapshot_selected(older_label)
        _wait_for_task(app)
        restore_view._select_all()
        target = tmp_path / "restored"
        (target).mkdir()
        (target / "notes.txt").write_text("keep this copy", encoding="utf-8")
        restore_view.restore_elsewhere_var.set(True)
        restore_view._restore_target_toggled()
        restore_view._target = target
        restore_view.conflict_menu.set("Keep both")
        restore_view._restore()
        _wait_for_task(app)
        assert (target / "notes.restored.txt").read_text(encoding="utf-8") == (
            "first version"
        )
        assert (target / "notes.txt").read_text(encoding="utf-8") == "keep this copy"

        app.show_view("settings")
        settings_view = app.current_view
        assert isinstance(settings_view, SettingsView)
        settings_view.theme_menu.set("Dark")
        settings_view.retention_entry.delete(0, "end")
        settings_view.retention_entry.insert(0, "4")
        settings_view.save_button.invoke()
        _wait_for_task(app)
        assert service.get_settings() == Settings(
            theme="dark",
            default_destination=None,
            default_retention_count=4,
            default_compress=False,
        )

        app._request_close()
        deadline = time.monotonic() + 5
        closed = False
        while time.monotonic() < deadline:
            try:
                app.update()
                if not app.winfo_exists():
                    closed = True
                    break
            except tk.TclError:
                closed = True
                break
            time.sleep(0.01)
        assert closed
    finally:
        try:
            app.destroy()
        except tk.TclError:
            pass
        service.shutdown()


def _wait_for_task(app: SafeSyncApp) -> None:
    """Pump the Tk event loop until the current and chained UI tasks finish."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        app.update()
        if app._active_task is None:
            app.update_idletasks()
            if app._active_task is None:
                return
        time.sleep(0.01)
    raise AssertionError("SafeSync UI task did not finish in time.")
