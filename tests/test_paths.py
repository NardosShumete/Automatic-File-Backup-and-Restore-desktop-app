"""Tests for platform-specific application data paths."""

from pathlib import Path

from safesync.utils import paths


def test_windows_data_directory_uses_appdata(
    monkeypatch, tmp_path: Path
) -> None:
    """Windows application data honors APPDATA."""
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))

    assert paths.get_app_data_dir() == tmp_path / "roaming" / "SafeSync"


def test_macos_data_directory_uses_application_support(
    monkeypatch, tmp_path: Path
) -> None:
    """macOS application data uses the user Application Support directory."""
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(paths.sys, "platform", "darwin")

    assert paths.get_app_data_dir() == (
        tmp_path / "Library" / "Application Support" / "SafeSync"
    )


def test_linux_data_directory_honors_xdg_data_home(
    monkeypatch, tmp_path: Path
) -> None:
    """Linux application data honors XDG_DATA_HOME."""
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    assert paths.get_app_data_dir() == tmp_path / "data" / "SafeSync"


def test_log_paths_live_under_app_data_directory(
    monkeypatch, tmp_path: Path
) -> None:
    """The rotating log directory follows the same platform data root."""
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    assert paths.get_log_dir() == tmp_path / "data" / "SafeSync" / "logs"
    assert paths.get_log_path() == (
        tmp_path / "data" / "SafeSync" / "logs" / "safesync.log"
    )
