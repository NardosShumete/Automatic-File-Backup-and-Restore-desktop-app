"""Tests for user-facing error guidance and platform helpers."""

from __future__ import annotations

import errno
import logging
from pathlib import Path

import pytest

from safesync.ui.components import friendly_error, friendly_error_message
from safesync.utils import logger as logger_utils
from safesync.utils import paths


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (PermissionError(errno.EACCES, "Permission denied"), "permissions"),
        (OSError(errno.ENOSPC, "No space left on device"), "drive is full"),
        (FileNotFoundError(errno.ENOENT, "No such file or directory"), "can't be found"),
        (OSError(errno.EBUSY, "Resource busy"), "in use by another app"),
        (OSError(errno.ENODEV, "No such device"), "backup drive is unavailable"),
    ],
)
def test_friendly_error_gives_actionable_os_guidance(
    error: OSError, expected: str
) -> None:
    """Common backup and restore errors produce next steps without tracebacks."""
    message = friendly_error(error)

    assert expected in message
    assert "Traceback" not in message


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("[Errno 13] Permission denied: file.txt", "permissions"),
        ("[Errno 28] No space left on device", "drive is full"),
        ("[Errno 2] No such file or directory", "can't be found"),
        ("[WinError 32] Being used by another process", "in use by another app"),
        ("[WinError 21] Device is not ready", "backup drive is unavailable"),
    ],
)
def test_backup_result_errors_have_actionable_guidance(
    message: str, expected: str
) -> None:
    """String errors returned by the backup engine are shown in plain English."""
    assert expected in friendly_error_message(message)
    assert "Traceback" not in friendly_error_message(message)


def test_logger_rotates_and_honors_log_level(tmp_path: Path) -> None:
    """The application logger writes severity levels and rotates old files."""
    app_logger = logging.getLogger("safesync")
    previous_handlers = app_logger.handlers[:]
    previous_level = app_logger.level
    for handler in previous_handlers:
        app_logger.removeHandler(handler)
        handler.close()
    try:
        log_path = tmp_path / "logs" / "safesync.log"
        configured = logger_utils.configure_logger(
            log_path,
            level=logging.DEBUG,
            max_bytes=180,
            backup_count=2,
        )
        configured.debug("debug record")
        configured.info("first " + "x" * 70)
        configured.warning("second " + "y" * 70)

        assert configured.level == logging.DEBUG
        assert log_path.is_file()
        assert Path(f"{log_path}.1").is_file()
        assert "WARNING" in log_path.read_text(encoding="utf-8")
        assert "DEBUG" in Path(f"{log_path}.1").read_text(encoding="utf-8")
    finally:
        for handler in app_logger.handlers[:]:
            app_logger.removeHandler(handler)
            handler.close()
        app_logger.setLevel(previous_level)
        for handler in previous_handlers:
            app_logger.addHandler(handler)


def test_open_directory_uses_linux_file_manager(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log-folder action launches xdg-open without using a shell."""
    folder = tmp_path / "logs"
    folder.mkdir()
    calls: list[list[str]] = []
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setattr(paths.shutil, "which", lambda _name: "/usr/bin/xdg-open")
    monkeypatch.setattr(paths.subprocess, "Popen", lambda args, **_kwargs: calls.append(args))

    paths.open_directory(folder)

    assert calls == [["/usr/bin/xdg-open", str(folder.resolve())]]
