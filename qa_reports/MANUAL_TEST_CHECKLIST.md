# Manual QA Test Checklist (Packaged Executable)

Run these checks using the packaged `SafeSync.exe` on a dedicated test account or with `APPDATA` pointed to a temporary folder (e.g., `set APPDATA=%TEMP%\SafeSyncManualQA` before launching) and strictly using synthetic test folders — never personal data.

---

## 1. Launch, Packaging & Appearance
- [ ] Double-click `SafeSync.exe` on Windows (also test on a machine without Python installed if possible): verify the window launches with no console window, no missing theme/font dialogs, and no traceback popup.
- [ ] Verify sidebar icons render crisply in **System**, **Light**, and **Dark** themes and update when hovering or switching active views.
- [ ] Resize the window down to minimum (`1024x700`) and verify no buttons, labels, or scrollbars clip or become unreachable.
- [ ] In **Settings**, switch Appearance from Dark to Light *without* clicking **Save settings**, then switch to **Dashboard** (documents current known issue: previewed theme persists for the session).
- [ ] Click **Settings → Open log folder** and verify Windows Explorer opens `%APPDATA%\SafeSync\logs` containing `safesync.log`.

## 2. Backup Jobs Form & Folder Picker
- [ ] In **Settings**, set a Default destination, Default retention (e.g., `5`), and check "Compress new snapshots by default", then save. Switch to **Backup Jobs** and click **New** to verify whether defaults pre-fill (known gap: currently hardcoded to empty / `10` / unchecked).
- [ ] Click **Add folder...**, then **Cancel** the OS directory picker; verify existing source folders are unchanged. Repeat for **Choose destination...** after typing a path; verify cancelling preserves the typed path.
- [ ] Click **Add folder...** and pick 2+ folders; verify wrapping/layout in the source summary label and test **Remove last**.
- [ ] Test invalid form inputs and confirm clear, non-technical error messages (no Python errors):
  - [ ] Empty job name, no source folders, empty destination.
  - [ ] Destination inside source, source inside destination, destination equal to source.
  - [ ] Retention `0`, `-1`, and non-numeric `"abc"` (known bug: `"abc"` shows raw `int()` error text).
  - [ ] Bad schedules: daily `"8:30"` or `"25:00"`, weekly `"monday@08:30"`, interval `"0"` or `"99999999999"` (known bug: large number causes unhandled `OverflowError`).
- [ ] Navigate the entire **Backup Jobs** form using only `Tab` / `Shift-Tab` / `Space` / `Enter`; verify focus rings remain visible and scrolling keeps the focused widget in view.

## 3. Backup Execution, Progress & Cancellation
- [ ] On **Dashboard**, run **Back Up Now** on a job with ~500+ MB or ~2,000 files so progress bar updates are observable.
- [ ] Verify the progress bar advances smoothly, current file name updates, sidebar navigation buttons disable during the task, and re-enable on completion.
- [ ] Start another backup and click **Cancel** in the progress panel mid-run; confirm status indicates cancellation and no snapshot folder or `.tmp_*` folder remains on disk.
- [ ] **Real-time watcher & close-window test:**
  - [ ] Enable "Back up after file changes" on a test job with a sizable file (~200 MB).
  - [ ] Modify a file in the source folder to trigger the watcher backup, then immediately click the window **X** button while it is backing up.
  - [ ] Test **Cancel** ("keep SafeSync open"), then **X** -> **Yes** ("wait for it to finish") — verify whether the window stays open until the watcher backup finishes and writes a complete snapshot (known bug: window currently closes prematurely for watcher backups!).
  - [ ] Repeat with **X** -> **No** ("cancel it and then exit") during a manual **Back Up Now**.

## 4. Restore & Conflict Policies
- [ ] In **Restore**, select a job and verify the snapshot list, file list, and sizes populate cleanly (test a snapshot with 1,500+ files to verify UI responsiveness while chunk-rendering checkboxes).
- [ ] Click **Select all** while files are still loading, then **Clear**, then check specific files.
- [ ] Test **Skip**, **Keep both**, and **Overwrite** (confirm the overwrite `Yes/No` modal appears and choosing **No** aborts without modifying target files).
- [ ] Verify **Keep both** in an empty target folder (known bug: renames non-conflicting files to `*.restored.*`).
- [ ] Test **Restore to a different folder** -> click **Choose folder...** -> Cancel -> confirm previous target label is preserved.
- [ ] Test **Delete snapshot**: confirm confirmation prompt appears and snapshot files + dropdown entry disappear. (Also test deleting a snapshot containing a read-only file — known bug: fails with `[WinError 5]`).

## 5. Hardware / OS Edge Cases
- [ ] Run a backup to a removable USB drive formatted as **FAT32** or **exFAT** to verify copy fallback when hard links are unsupported.
- [ ] Unplug the USB drive mid-backup or before clicking **Back Up Now**; verify the UI displays plain-English guidance ("The backup drive is unavailable...") and no partial snapshot is created.
- [ ] Open a file exclusively in another application (e.g., Microsoft Excel / locked `.docx`), run a backup, and verify the remaining files still back up and the warning references a file in use.
