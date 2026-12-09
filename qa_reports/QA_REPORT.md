# SafeSync Pre-Release QA Audit Report

**Audit Date:** 2026-12-09  
**Target Environment:** Windows 11 (`10.0.26300-SP0`), Python `3.15.2`  
**Recommendation:** **NO-GO** for public GitHub release until blocking issues are resolved.

---

## Executive Summary & Test Matrix

| Area | Checks / Tests Run | Result | Key Findings |
| --- | --- | --- | --- |
| **1. Baseline (venv, pytest, lint, audit)** | Clean venv (`requirements.txt`, `requirements-dev.txt`), `pytest -v -W default` (57 tests), `ruff`, `mypy`, `pip-audit` | **Partial Fail** | `pytest`: **57 passed in 3.57s** unsandboxed (0 warnings); inside Windows sandbox 1 failed (`WinError 5` on `os.link`) and 1 crashed (`0xc0000008` dual `CTk()`). `ruff`: **27 errors** (87 with `E,F,W,I,B,UP`). `mypy`: **29 errors** in 7 files. `pip-audit`: 0 vulns in `requirements.txt`; 2 advisories (`PYSEC-2026-1845`) on dev-only `pytest==8.3.5`. |
| **2. Backup Engine** | 17 targeted edge-case scenarios + killed-process & deep-path retests | **Fail** | **6 defects found**: read-only files break retention/cleanup (`WinError 5`), Windows directory junctions (`mklink /J`) bypass symlink skip, ZIP mode collides on user `manifest.json`, same-size+same-mtime edits missed, corrupted prior snapshots hard-linked silently, empty directories dropped, killed-process `.tmp_*` kept 24h. |
| **3. Restore Engine** | File/folder/snapshot restores, conflict policies, traversal/zip-slip, corrupted ZIPs & manifests | **Fail** | Path traversal & zip-slip blocked. **2 defects + 1 perf bug found**: `keep_both` renames non-conflicting files, `overwrite` onto read-only target fails (`WinError 5`), selected-file restore is `O(N^2)` in `AppService.restore`. |
| **4. Persistence, Scheduler & Watcher** | Fresh/corrupt/locked/old-schema DB, job CRUD, triggers, overlap guard, missed runs, watcher debounce & shutdown race | **Fail** | Overlap guard & watcher loop prevention pass. **4 defects found**: `Scheduler.shutdown(wait=True)` returns while a `FileWatcher` backup is still running, zero DB schema migration support, unhandled `OverflowError` on large intervals, unvalidated DB `schedule_value` / `AppService.save_job` missing source checks, missed runs skipped on startup. |
| **5. UI Code Review & Targeted Checks** | Static audit of `safesync/ui/*.py` + targeted UI probes (`JobsView`, `SettingsView`, `RestoreView`) | **Fail** | Thread queue & `style.py` tokens clean. **5 defects found**: `JobsView` ignores `Settings` defaults, raw `int()` `ValueError` leaks in `JobsView._save_job`, unhandled `ValueError` in `SettingsView._load_settings`, failed/cancelled snapshots selectable in `RestoreView`, unsaved theme preview persists for session. |
| **6. Packaging & Release Readiness** | `SafeSync.spec`, clean PyInstaller build, `.exe` & `main.py` smoke launch, `README.md`, `LICENSE`, `CHANGELOG.md`, `git status` | **Fail** | Clean `SafeSync.spec` build & smoke launch succeed. **Release blockers**: `LICENSE` still contains `[Copyright holder]`, `CHANGELOG.md` has only `## Unreleased`, workspace has uncommitted changes (`README.md`, `components.py`, `test_ui_components.py`), stale screenshots, `.gitignore` ignores `*.spec`. |

---

## Blocking Issues for GitHub Release (Must Fix Before Release)

1. **[Critical] Read-only files break snapshot retention, failed-backup cleanup, and snapshot deletion on Windows** (Finding #1)
2. **[Critical] Windows directory junctions (`mklink /J`) bypass symlink exclusion and back up external directories** (Finding #2)
3. **[Critical] `Scheduler.shutdown(wait=True)` returns before active `FileWatcher` backups complete** (Finding #3)
4. **[High] ZIP snapshot corrupts verification and shadows user file named `manifest.json`** (Finding #4)
5. **[High] Release metadata blockers: `[Copyright holder]` placeholder in `LICENSE`, `## Unreleased` in `CHANGELOG.md`, and dirty working tree** (Finding #14)

---

## Detailed Findings (Ordered by Severity)

### 1. [Critical] Read-Only Source Files Break Snapshot Retention, Cancel Cleanup, and Manual Deletion on Windows

- **Location:** [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L196), [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L417), [versioning.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/versioning.py#L52), [versioning.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/versioning.py#L71), [app_service.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/services/app_service.py#L296)
- **Evidence:**
  - `test_backup_audit.py` (`readonly_files_retention_and_cancel`):
    ```text
    Could not prune old snapshot C:\Users\Netro\AppData\Local\Temp\safesync_qa_s_gi22ag\dst\2026-12-09_20-29-17
    PermissionError: [WinError 5] Access is denied: '...\2026-12-09_20-29-17\files\readonly.txt'
    [FAIL] readonly_files_retention_and_cancel: RuntimeError: Retention failed on read-only file! r2.errors=("Snapshot saved, but retention cleanup failed: [WinError 5] Access is denied: '...'",), r1_exists=True
    ```
  - `test_extra_service_gaps.py`:
    ```text
    delete_snapshot_readonly raised PermissionError: [WinError 5] Access is denied: '...\files\ro.txt'
    ```
- **Impact:** Any backup job containing even one read-only file cannot prune old snapshots (leading to unbounded disk growth and repeated warning popups), cannot clean up `.tmp_*` folders after cancellation/failure, and cannot delete snapshots from the Restore screen.
- **Reproduction Steps:**
  1. Create a file `readonly.txt` in a source folder and mark it read-only (`os.chmod(path, stat.S_IREAD)` or Windows `attrib +R`).
  2. Run `BackupEngine(retention_count=1).backup(source, destination)` twice.
  3. Observe `r2.errors` contains `[WinError 5] Access is denied` and the first snapshot remains on disk.
  4. Calling `AppService.delete_snapshot(...)` on that snapshot also fails with `PermissionError`.
- **Suggested Fix:** Add an `onerror` / `onexc` handler to all `shutil.rmtree` calls in `versioning.py`, `backup_engine.py`, and `app_service.py` that clears the read-only attribute (`os.chmod(path, stat.S_IWRITE)`) before retrying `unlink` (taking care only to chmod inside SafeSync-owned snapshot/temp directories). Alternatively, clear `S_IWRITE` or avoid copying Windows read-only bit onto backup storage files.

---

### 2. [Critical] Windows Directory Junctions (`mklink /J`) Bypass Symlink Checks and Back Up External Paths

- **Location:** [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L238)
- **Evidence:**
  - `test_backup_audit.py` (`windows_directory_junction`):
    ```text
    [FAIL] windows_directory_junction: RuntimeError: Windows directory junction (mklink /J) was NOT treated as symlink and backed up external folder! copied=('junc_outside/outside_secret.txt', 'normal.txt'), is_symlink=False, is_junction=True
    ```
- **Impact:** Unlike symlinks, Windows directory junctions can be created without Administrator privileges or Developer Mode. Because `directory_path.is_symlink()` returns `False` for junctions in Python on Windows, `BackupEngine` traverses into junctions pointing outside the source directory (data leakage, unexpected huge backups, or infinite/deep recursion if a junction points to an ancestor or into the backup destination, bypassing `validate_disjoint_paths`).
- **Reproduction Steps:**
  1. Create `outside_dir/outside_secret.txt` outside `source`.
  2. Run `mklink /J source\junc_outside outside_dir`.
  3. Run `BackupEngine().backup(source, destination)`.
  4. Observe `junc_outside/outside_secret.txt` is copied into the snapshot.
- **Suggested Fix:** In `_collect_files`, skip directory junctions and reparse points in addition to symlinks (e.g., check `getattr(directory_path, "is_junction", lambda: False)()` on Python 3.12+ and `os.lstat(directory_path).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT` on Windows for Python 3.10–3.11 compatibility).

---

### 3. [Critical] `Scheduler.shutdown(wait=True)` Returns Before Active `FileWatcher` Backups Finish

- **Location:** [scheduler.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/scheduler.py#L124-L140), [watcher.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/watcher.py#L40-L42), [watcher.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/watcher.py#L117-L130)
- **Evidence:**
  - `test_persistence_scheduler_watcher_audit.py` (`watcher_debounce_loop_and_shutdown_race`):
    ```text
    [FAIL] watcher_debounce_loop_and_shutdown_race: RuntimeError: Scheduler.shutdown(wait=True) returned BEFORE an active FileWatcher backup finished!
    ```
- **Impact:** `FileWatcher` executes `self.run_job` inside a `daemon=True` `threading.Timer` thread. `FileWatcher.stop()` only cancels *pending* timers and joins the watchdog `Observer` thread; `APScheduler.shutdown(wait=True)` only waits for APScheduler's pool. Consequently, when the user closes SafeSync during a real-time backup (even if they click **Yes: wait for it to finish** in `_request_close`), `shutdown(wait=True)` returns immediately, the window closes, and the Python process terminates the active backup thread mid-write—leaving incomplete `.tmp_*` data on disk and no SQLite snapshot/log record.
- **Reproduction Steps:**
  1. Enable `watch_enabled=True` on a job and start `Scheduler`.
  2. Modify a source file and wait for the watcher callback to enter `BackupEngine.backup`.
  3. Call `scheduler.shutdown(wait=True)` while the backup is running.
  4. Observe `shutdown(wait=True)` returns immediately while `scheduler.has_running_jobs` is still `True`.
- **Suggested Fix:** Track active `run_job` futures/threads or acquire/wait on all per-job locks in `Scheduler.shutdown(wait=True)` (or submit watcher callbacks to a tracked executor/APScheduler one-shot job) so `shutdown(wait=True)` genuinely blocks until every running backup finishes or cancels cleanly.

---

### 4. [High] ZIP Snapshot Corrupts Verification and Shadows Any User File Named `manifest.json`

- **Location:** [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L170-L174), [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L492), [restore_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/restore_engine.py#L407)
- **Evidence:**
  - `test_backup_audit.py` (`unicode_spaces_and_manifest_name`):
    ```text
    zipfile\__init__.py:1755: UserWarning: Duplicate name: 'manifest.json'
    [FAIL] unicode_spaces_and_manifest_name: RuntimeError: ZIP backup with user 'manifest.json' corrupted verification! errors=('manifest.json: File size does not match the manifest.',)
    ```
- **Impact:** If a source directory has a top-level `manifest.json` (common in web extensions, JS/Node/C# packages, datasets), compressed ZIP backups write two entries named `manifest.json` inside `snapshot.zip`. `RestoreEngine` then reads the SafeSync metadata `manifest.json` when verifying or restoring the user's `manifest.json`, causing integrity verification and restore to fail—the user's `manifest.json` cannot be restored via SafeSync.
- **Reproduction Steps:**
  1. Place a `manifest.json` file at the root of a source folder.
  2. Run `BackupEngine(compress=True).backup(source, destination)`.
  3. Run `RestoreEngine().verify_snapshot(result.snapshot_path)` or `restore_snapshot(...)`.
- **Suggested Fix:** Namespace user files inside `snapshot.zip` under a `files/` prefix (mirroring folder snapshots) while keeping SafeSync's metadata at root `manifest.json`, or store SafeSync's metadata under `.safesync-manifest.json` / sidecar only.

---

### 5. [High] Incremental Backup Silently Skips Modifications Preserving Size and `mtime_ns` and Propagates Prior Snapshot Corruption

- **Location:** [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L289-L294), [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L330-L353)
- **Evidence:**
  - `test_backup_audit.py` (`same_mtime_same_size_modification`):
    ```text
    [FAIL] same_mtime_same_size_modification: RuntimeError: Same-size + same-mtime_ns edit missed! Snap2 has 'AAAA' instead of 'BBBB' (linked=('stealth.txt',))
    ```
  - `test_backup_audit.py` (`corrupted_prev_snapshot_hardlink_propagation`):
    ```text
    [FAIL] corrupted_prev_snapshot_hardlink_propagation: RuntimeError: Incremental backup hard-linked corrupted prev snapshot into snap2 without verifying! snap2.linked=('important.txt',), errors=('important.txt: SHA-256 mismatch.',)
    ```
  - Also observed in sandbox run (`task-132`): when `os.link` failed on a corrupted `previous_file`, `_copy_file(previous_file, destination_file, prior.sha256, token)` failed hash comparison and **silently skipped** the file in snapshot 2 (resulting in a 0-file snapshot where `verify_snapshot` returned `valid=True`).
- **Impact:**
  1. Edits that preserve file size and `mtime_ns` (e.g., encrypted containers, `robocopy`/archive tools preserving timestamps, or coarse filesystem timestamps) are silently missed in incremental folder backups.
  2. Silent bit-rot in snapshot 1 is hard-linked into every future incremental snapshot without detection, defeating snapshot redundancy; if hard-linking fails, the file is silently dropped from snapshot 2.
- **Reproduction Steps:**
  1. Back up `stealth.txt` containing `"AAAA"`. Overwrite with `"BBBB"` and restore its original `mtime_ns` via `os.utime(..., ns=...)`. Run a second `BackupEngine().backup(...)` and inspect snapshot 2's file content.
  2. Corrupt a file in snapshot 1 (`"good data"` -> `"bad! data"`), then run an incremental backup without changing the source. Run `verify_snapshot` on snapshot 2.
- **Suggested Fix:** Either hash source files or verify `previous_file` against `prior.sha256` before hard-linking (and if `previous_file` fails verification, re-copy from `source_file` instead of skipping or linking corruption); document the speed/integrity trade-off or add a configurable verify-before-link / checksum option.

---

### 6. [High] `keep_both` Restore Policy Renames Non-Conflicting Files; `overwrite` Fails on Read-Only Targets

- **Location:** [restore_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/restore_engine.py#L214-L218), [restore_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/restore_engine.py#L288)
- **Evidence:**
  - `test_extra_backup_restore.py`:
    ```text
    keep_both_no_conflict: files_created=['fresh.restored.txt', 'note.restored.txt']
    overwrite_readonly_target: restored=(), errors=("note.txt: [WinError 5] Access is denied: '...\\.note.txt.safesync-...tmp' -> '...\\note.txt'",)
    ```
- **Impact:**
  1. When restoring multiple files with "Keep both" into a clean/empty directory (or a directory where only 1 of 100 files conflicts), **all** restored files are renamed to `*.restored.*` even when no file exists at the destination.
  2. Choosing "Overwrite" (after confirming the overwrite dialog) fails with `[WinError 5] Access is denied` whenever the existing destination file is read-only.
- **Reproduction Steps:**
  1. Restore a snapshot containing `fresh.txt` and `note.txt` into an empty target folder with `conflict_policy="keep_both"`. Both files are written as `fresh.restored.txt` and `note.restored.txt`.
  2. Place a read-only `note.txt` in target and call `restore_file(..., conflict_policy="overwrite")`.
- **Suggested Fix:** Only invoke `_keep_both_path` when `output_path.exists()` (or `output_path.is_symlink()`) is `True`. For confirmed `"overwrite"`, if `os.replace` raises `PermissionError` on an existing read-only file, clear `S_IWRITE` before replacing (or warn clearly).

---

### 7. [High] No SQLite Schema Migration Support Across Versions

- **Location:** [database.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/data/database.py#L89-L145)
- **Evidence:**
  - `test_persistence_scheduler_watcher_audit.py` (`db_fresh_corrupt_locked_migration`):
    ```text
    [FAIL] db_fresh_corrupt_locked_migration: RuntimeError: Older schema DB has NO migration logic and fails on list_jobs(): IndexError: No item with that key
    ```
- **Impact:** `Database.initialize()` only executes `CREATE TABLE IF NOT EXISTS ...` and tracks no `PRAGMA user_version`. Opening a database created by an earlier schema version lacking newer columns (such as `watch_enabled` or `files_linked`) crashes `list_jobs()` / `list_snapshots()` at runtime.
- **Reproduction Steps:**
  1. Create a SQLite file with `jobs` and `snapshots` tables omitting `watch_enabled` and `files_linked`.
  2. Open it with `Database(path)` and call `list_jobs()`.
- **Suggested Fix:** Track schema version via `PRAGMA user_version` in `Database.initialize()` and run idempotent `ALTER TABLE` migrations for older versions.

---

### 8. [High] `SettingsView` Defaults Are Ignored by `JobsView`, and Corrupt `settings.json` Crashes Settings Screen

- **Location:** [jobs_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/jobs_view.py#L238-L267), [jobs_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/jobs_view.py#L414-L431), [settings_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/settings_view.py#L224-L235), [README.md](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/README.md#L84)
- **Evidence:**
  - Headless UI verification run:
    ```text
    JobsView defaults: dest= '' ret= '10' compress= False
    SettingsView on corrupt JSON raised ValueError: Could not read settings file C:\Users\Netro\AppData\Local\Temp\tmpw1d0plq4\settings.json: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
    ```
    (Tested after saving `Settings(theme='dark', default_destination=p/'def_dst', default_retention_count=7, default_compress=True)`.)
- **Impact:**
  1. The Settings page ("Set your preferred appearance and defaults for new backup jobs") and `README.md` promise default destination, retention, and compression for new jobs, but `JobsView` hardcodes `dest=''`, `retention='10'`, and `compress=False` and never reads `service.get_settings()`.
  2. If `settings.json` becomes malformed on disk while SafeSync is running, clicking **Settings** raises an unhandled `ValueError` inside the Tk callback and leaves the screen broken.
- **Reproduction Steps:**
  1. In Settings, set a default destination, retention `7`, and compress `True`, then save.
  2. Switch to Backup Jobs (or click New) -> fields still show empty destination, retention `10`, compress unchecked.
  3. Write invalid JSON into `settings.json` and click Settings -> unhandled `ValueError`.
- **Suggested Fix:** Populate new-job defaults in `JobsView` from `self.app.service.get_settings()` during initialization and `_new_job()`, and wrap `SettingsView._load_settings()` in `try/except ValueError` with `messagebox.showerror` / fallback defaults.

---

### 9. [Medium] Unhandled `OverflowError` on Large Interval Schedules & Raw `ValueError` Leak in Job Form

- **Location:** [scheduler.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/scheduler.py#L113), [scheduler.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/scheduler.py#L399), [jobs_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/jobs_view.py#L476-L491)
- **Evidence:**
  - `test_extra_service_gaps.py`:
    ```text
    huge_interval raised OverflowError: date value out of range
    ```
  - `JobsView._save_job` test with `"abc"` retention:
    ```text
    Testing JobsView._save_job non-int retention:
    [{'text': "invalid literal for int() with base 10: 'abc'", 'text_color': ('#B91C1C', '#F87171')}]
    ```
- **Impact:**
  1. Entering a very large integer for an interval schedule (e.g., `99999999999`) passes `build_trigger`'s `minutes < 1` check and causes APScheduler's `IntervalTrigger` to raise `OverflowError`, which is uncaught in `JobsView._save_job` (`except (ValueError, OSError)`), `Scheduler.refresh` (`except (TypeError, ValueError)`), and `SafeSyncApp._show_error` (falls back to generic error).
  2. Entering non-numeric text (e.g., `"abc"`, `""`, `"1.5"`) in Backup Jobs retention exposes raw Python `int()` exception text (`invalid literal for int() with base 10: 'abc'`) directly in `error_label` (unlike `SettingsView._save`, which catches `ValueError` and displays a user-friendly string).
- **Suggested Fix:** Enforce an upper bound on interval minutes in `build_trigger` (raising `ValueError`), and parse `retention_entry` in `JobsView._save_job` with a dedicated `ValueError` message matching `SettingsView._save`.

---

### 10. [Medium] `O(N^2)` Selected-File Restore Performance in `AppService.restore`

- **Location:** [app_service.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/services/app_service.py#L231-L260), [restore_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/restore_engine.py#L173-L206)
- **Evidence:**
  - `test_extra_service_gaps.py` (1,000 tiny files in a ZIP snapshot):
    ```text
    restore_1000_zip: selected_paths=None took 1.528s; selected_paths=all(1000) took 14.446s (errors=0)
    ```
- **Impact:** When the UI calls `service.restore(..., selected_paths=selected)`, `AppService.restore` calls `RestoreEngine.restore_file` in a loop. Every iteration re-opens `snapshot.zip`, re-validates all archive headers (`_validate_archive_entries`), and re-parses `manifest.json`. For large snapshots (e.g., 5,000–10,000 files), selecting all files in Restore View scales quadratically (`O(N^2)`).
- **Suggested Fix:** Add a batch `selected_paths: Sequence[str] | None` parameter to `RestoreEngine.restore_snapshot` (or `_restore`) so the manifest and ZIP archive are opened and validated once per restore operation.

---

### 11. [Medium] Killed Backups Leave `.tmp_*` Folders for 24 Hours and Hide Their Storage Consumption

- **Location:** [versioning.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/versioning.py#L12), [versioning.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/versioning.py#L35-L54), [app_service.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/services/app_service.py#L362-L364)
- **Evidence:**
  - `test_extra_backup_restore.py`:
    ```text
    killed_process_cleanup: snaps_after_kill=0, tmps_after_kill=1, next_ok=True, tmps_after_next=1
    ```
- **Impact:** If SafeSync crashes or is killed mid-backup, no partial snapshot is marked complete (good), but the partial `.tmp_*` directory remains on disk for 24 hours (`STALE_TEMP_AGE_SECONDS = 86400`) even across subsequent backups, and `DashboardView`'s "Backup storage" total excludes `.tmp_*` folders—hiding wasted disk space from the user.
- **Suggested Fix:** Track active job temp folders or use lockfiles/PID markers inside `.tmp_*` so SafeSync can immediately reclaim abandoned `.tmp_*` folders from dead processes on the next backup or startup (while still protecting concurrent runs).

---

### 12. [Medium] Empty Source Directories Are Not Backed Up or Restored

- **Location:** [backup_engine.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/backup_engine.py#L225-L246)
- **Evidence:**
  - `test_backup_audit.py` (`empty_folders_and_empty_files`):
    ```text
    [FAIL] empty_folders_and_empty_files: RuntimeError: Empty directories were NOT backed up or restored!
    ```
- **Impact:** `_collect_files` only records files (`os.walk` filenames). Empty folders in source trees are absent from snapshots, `manifest.json`, and restored directories.
- **Suggested Fix:** Record empty directories (or all directories) in `manifest.json` (e.g. a `"directories"` list) and recreate them in folder/ZIP snapshots and restores.

---

### 13. [Medium] Missed Scheduled Runs While Closed Are Not Detected on Startup

- **Location:** [scheduler.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/scheduler.py#L103-L112)
- **Evidence:**
  - `test_persistence_scheduler_watcher_audit.py` (`app_service_validation_and_concurrency`):
    ```text
    (missed daily run on startup: snaps_triggered=0, next_run_at=2026-12-10 20:25:00+03:00)
    ```
- **Impact:** Although `misfire_grace_time=3600` is configured on APScheduler jobs, `BackgroundScheduler` uses APScheduler's in-memory job store. When SafeSync starts after being closed past a scheduled run time, APScheduler schedules strictly from the current time forward without checking `snapshots` history. Users who open the app after a missed daily/weekly backup do not get a catch-up run.
- **Suggested Fix:** Either document explicitly in the UI/README that schedules only fire while open with no startup catch-up, or check `last_snapshot.completed_at` against the schedule on `Scheduler.start()` to offer/trigger catch-up runs.

---

### 14. [High] Packaging & Release Readiness Gaps (`LICENSE`, `CHANGELOG.md`, `.gitignore`, Dirty Tree, Stale Screenshots)

- **Location:** [LICENSE](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/LICENSE#L3), [CHANGELOG.md](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/CHANGELOG.md#L1-L11), [.gitignore](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/.gitignore#L8), [SafeSync.spec](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/SafeSync.spec#L36-L39), [screenshots/dashboard.png](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/screenshots/dashboard.png)
- **Evidence:**
  - `LICENSE` line 3: `Copyright (c) 2026 [Copyright holder]` (contradicts `README.md` line 172 instruction to replace `[Copyright holder]` before distribution).
  - `CHANGELOG.md` line 3: only contains `## Unreleased` with no release version or date; `pyproject.toml` has no `[project]` version metadata.
  - `git status`: pre-existing uncommitted local modifications in `README.md`, `safesync/ui/components.py`, and `tests/test_ui_components.py`, plus local `build/` and `dist/SafeSync.exe`.
  - `.gitignore` line 8 lists `*.spec` even though `SafeSync.spec` is committed to Git.
  - `SafeSync.spec` line 36 sets `disable_windowed_traceback=False` (any uncaught crash outside `main.py` displays a raw PyInstaller traceback popup) and line 39 sets `codesign_identity=None` (unsigned Windows `.exe`, triggers SmartScreen).
  - `screenshots/` images (`dashboard.png`, `backup-jobs.png`, `restore.png`) reflect pre-`b7ada48` styling (`·` separators instead of `|`, no sidebar icons).
- **Suggested Fix:** Fill in copyright holder in `LICENSE`, tag a version/date in `CHANGELOG.md` (and optionally `pyproject.toml`), commit/clean pending changes, change `.gitignore` from `*.spec` to specific build outputs if `SafeSync.spec` stays tracked, set `disable_windowed_traceback=True` in `SafeSync.spec`, and refresh `screenshots/` for release notes.

---

### 15. [Low / Medium] Validation, Error-Handling, and UX Edge Cases in Persistence & UI

- **Location:** [database.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/data/database.py#L430-L449), [app_service.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/services/app_service.py#L107-L151), [app_service.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/services/app_service.py#L288-L289), [restore_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/restore_view.py#L340-L352), [restore_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/restore_view.py#L537-L541), [settings_view.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/ui/settings_view.py#L237-L239), [scheduler.py](file:///C:/Users/Netro/Desktop/Automatic%20File%20Backup%20and%20Restore/safesync/core/scheduler.py#L403-L409)
- **Evidence & Details:**
  1. `Database.add_job` persists invalid `schedule_value` (e.g., `'not-a-time'` for `daily`); `AppService.save_job` validates schedule via `build_trigger` but does not check `source_path.is_dir()` like `validate_job_configuration`.
  2. `RestoreView` lists `failed` and `cancelled` snapshots in the snapshot dropdown with `Restore selected` remaining enabled; clicking it shows generic warning text via `friendly_error_message`.
  3. `DashboardView._backup_finished` and `RestoreView._restore_finished` only surface `result.errors[0]` and map non-OS errors (such as `"SHA-256 does not match the manifest."` or `"Job ... is already running."`) to the generic `"Some files could not be backed up or restored..."` message.
  4. `AppService.delete_snapshot` raises `FileNotFoundError` if the snapshot folder was already deleted manually on disk, preventing cleanup of orphaned DB history entries.
  5. `SettingsView._preview_theme` changes `ctk.set_appearance_mode` immediately and leaves the previewed theme active even if the user navigates away without clicking **Save settings**.
  6. `JobsView` only offers `Remove last` for multiple source folders, and `_destination_for_source` keys multi-source subdirectories by index (`01_<name>`, `02_<name>`), so removing or reordering an earlier source shifts destination mapping.

---

### 16. [Low] Static Analysis, Code Hygiene, and Dev Dependency Advisories

- **Location:** Codebase-wide (`ruff`, `mypy`, `requirements-dev.txt`)
- **Evidence:**
  - `ruff check safesync tests main.py`: **27 findings** (`BLE001` in `main.py:20`; `SIM115` `tempfile.TemporaryFile` in `backup_engine.py:464`; unused imports `shutil` and `typing.Callable` in `restore_engine.py:11,17`, `json` and `ProgressCallback` in `app_service.py:5,15`, `ConflictPolicy` in `restore_view.py:14`; `UP035`/`UP017`/`I001`/`TRY004`/`SIM102`). Under `--select E,F,W,I,B,UP`: **87 findings** (including 60 `E501` line-length > 88).
  - `mypy --python-executable ... --ignore-missing-imports safesync main.py`: **29 errors in 7 files**, including mismatched 3-vs-4 return tuple typing on `_load_snapshot` (`restore_engine.py:118,173`), `int | None` `cursor.lastrowid` (`database.py:306,393`), `Observer` variable-as-type (`watcher.py:85`), `str` vs `ConflictPolicy` (`restore_view.py:522`), and nested `focus_in`/`focus_out` redefinition (`components.py:178,181`).
  - `pip-audit --path ...`: `pytest 8.3.5` in `requirements-dev.txt` flagged with `PYSEC-2026-1845` (fixed in `9.0.3`); runtime `requirements.txt` reported `No known vulnerabilities found`.
- **Suggested Fix:** Clean unused imports and mypy type errors (especially `_load_snapshot` `@overload`s), add `ruff`/`mypy` config to `pyproject.toml` if enforced, and bump `pytest>=9.0.3` in `requirements-dev.txt`.
