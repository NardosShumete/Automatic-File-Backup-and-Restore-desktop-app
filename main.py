"""SafeSync desktop application entry point."""

from __future__ import annotations

import tkinter.messagebox

from safesync.data.database import Database
from safesync.data.settings import SettingsStore
from safesync.services.app_service import AppService
from safesync.ui.app import SafeSyncApp
from safesync.ui.components import friendly_error
from safesync.utils.logger import configure_logger
from safesync.utils.paths import get_database_path, get_settings_path


def main() -> None:
    """Initialize persistence and launch the SafeSync desktop window."""
    try:
        logger = configure_logger()
    except Exception as error:
        tkinter.messagebox.showerror(
            "SafeSync could not start",
            friendly_error(error),
        )
        return
    try:
        database = Database(get_database_path(), logger=logger)
        settings_store = SettingsStore(get_settings_path())
        service = AppService(database, settings_store, logger=logger)
        app = SafeSyncApp(service, logger=logger)
    except Exception as error:
        logger.exception("SafeSync could not start")
        tkinter.messagebox.showerror(
            "SafeSync could not start",
            friendly_error(error),
        )
        return
    app.mainloop()


if __name__ == "__main__":
    main()
