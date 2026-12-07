"""Cross-platform paths for SafeSync application data."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAME = "SafeSync"


def get_app_data_dir(app_name: str = APP_NAME) -> Path:
    """Return the platform-appropriate per-user application data directory."""
    home = Path.home()
    if sys.platform == "win32":
        base_value = os.environ.get("APPDATA")
        base = Path(base_value) if base_value else home / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base_value = os.environ.get("XDG_DATA_HOME")
        base = Path(base_value) if base_value else home / ".local" / "share"
    return base / app_name


def get_database_path(app_name: str = APP_NAME) -> Path:
    """Return the default SQLite database path."""
    return get_app_data_dir(app_name) / "safesync.db"


def get_settings_path(app_name: str = APP_NAME) -> Path:
    """Return the default JSON settings path."""
    return get_app_data_dir(app_name) / "settings.json"


def get_log_dir(app_name: str = APP_NAME) -> Path:
    """Return the per-user SafeSync log directory."""
    return get_app_data_dir(app_name) / "logs"


def get_log_path(app_name: str = APP_NAME) -> Path:
    """Return the rotating application log file path."""
    return get_log_dir(app_name) / "safesync.log"


def open_directory(path: Path) -> None:
    """Open an existing directory in the platform's default file manager."""
    directory = Path(path).expanduser().resolve(strict=True)
    if not directory.is_dir():
        raise NotADirectoryError(f"Not a directory: {directory}")
    if sys.platform == "win32":
        os.startfile(str(directory))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(directory)], close_fds=True)
    else:
        opener = shutil.which("xdg-open")
        if opener is None:
            raise FileNotFoundError("Could not find xdg-open.")
        subprocess.Popen([opener, str(directory)], close_fds=True)


def validate_disjoint_paths(source: Path, destination: Path) -> None:
    """Reject source and destination paths that contain or equal one another."""
    source_path = Path(source).expanduser().resolve()
    destination_path = Path(destination).expanduser().resolve()
    if source_path == destination_path or source_path in destination_path.parents:
        raise ValueError("Destination cannot be inside the source folder.")
    if destination_path in source_path.parents:
        raise ValueError("Source cannot be inside the destination folder.")
