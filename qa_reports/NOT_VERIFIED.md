# Items Not Verified During Audit

The following items could not be verified in this environment and why:

1. **POSIX / Windows Symbolic Links (`os.symlink`)**
   - **Reason:** Running `os.symlink(...)` on this Windows 11 account fails with `[WinError 1314] A required privilege is not held by the client` (Administrator privilege or Windows Developer Mode is not enabled).
   - **Coverage Note:** `os.walk(..., followlinks=False)` and `directory_path.is_symlink()` were reviewed statically in [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L234-L243), and NTFS directory junctions (`mklink /J`) were tested dynamically (which exposed Finding #2). File symlinks pointing outside `source` and broken symlinks remain unverified at runtime.

2. **Files > 4 GiB (ZIP64 Runtime & Staging Disk Usage)**
   - **Reason:** Tested up to a 50 MiB file (`large_file_and_zip` passed). Multi-gigabyte (>4 GiB) files were not generated to avoid excessive disk I/O and time in temporary storage.
   - **Risk Note:** By inspection of [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L464), ZIP mode stages each file into `tempfile.TemporaryFile(mode="w+b")` on the OS system temp drive (`%TEMP%`) before writing to `snapshot.zip`, so backing up multi-GiB files to an external drive could exhaust the OS drive.

3. **Real Physical Full-Disk / Disconnected External Drive / `%TEMP%` Exhaustion**
   - **Reason:** No dedicated small partition, loopback disk image, or physical removable USB drive was mounted for destructive full-disk or hot-unplug testing.
   - **Coverage Note:** Full-disk behavior (`ENOSPC`) was tested via monkeypatching `_BackupStorageError(errno.ENOSPC, ...)` in `test_backup_audit.py` and existing `test_backup_engine.py`.

4. **Windows Environments Without `LongPathsEnabled`**
   - **Reason:** Paths ~345 chars (source) / ~450 chars (snapshot destination) succeeded on this Windows 11 host (`very_deep_path`). Systems where Windows `LongPathsEnabled` is disabled (`MAX_PATH = 260`) were not tested.

5. **FAT32 / exFAT Filesystems (Real Copy Fallback & Coarse Timestamp Resolution)**
   - **Reason:** Local temporary directory is NTFS. Copy fallback was verified via `os.link` raising `OSError(errno.EXDEV, ...)` monkeypatch (`hardlink_fallback`) and in the Windows sandbox where `CreateHardLink` fails with `WinError 5`. Real FAT32/exFAT 2-second mtime granularity behavior in incremental backups was not tested.

6. **Interactive Native GUI Workflows & Packaged `.exe` Visual Behavior**
   - **Reason:** Native GUI automation (OS file picker dialogs, modal `messagebox` interactions, dark/light visual layout, DPI scaling, window resizing, keyboard Tab cycling by a human, and clicking **X** during an active backup in the frozen executable) is unreliable or unavailable headlessly.
   - **Coverage Note:** Programmatic display tests (`test_ui_smoke.py`, `test_ui_workflow.py`) passed outside the sandbox, and `dist\SafeSync.exe` built from `SafeSync.spec` launched cleanly for 3s with temp `APPDATA`. Interactive tests are covered in [MANUAL_TEST_CHECKLIST.md](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/qa_reports/MANUAL_TEST_CHECKLIST.md).

7. **Linux and macOS Builds & Runtime Behavior**
   - **Reason:** Audit was performed strictly on Windows 11 (`win32`). `python3-tk` installation, `xdg-open` / `open` log-folder invocation, POSIX permissions (`chmod 0o000`), `inotify`/`fsevents` file watchers, and Linux/macOS PyInstaller executables were not tested.

8. **Python 3.10–3.14 Compatibility**
   - **Reason:** `README.md` specifies Python 3.10+, and audit tests ran only on Python `3.15.2` (though static scan found no Python >3.10 syntax in `safesync/`).
