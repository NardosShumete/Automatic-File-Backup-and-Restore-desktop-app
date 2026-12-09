# SafeSync

SafeSync is a cross-platform desktop backup and restore application written in
Python. It creates versioned folder or ZIP snapshots, detects changed files,
and restores selected files with explicit conflict handling.

## Features

- Incremental folder snapshots with SHA-256 manifests and integrity checks.
- Optional compressed ZIP snapshots and configurable retention.
- Restore a snapshot or selected files, with skip, keep-both, and confirmed
  overwrite conflict policies.
- SQLite job/history storage and atomic JSON preferences.
- Manual, daily, weekly, and interval schedules, plus optional debounced
  real-time watching.
- Dashboard, Backup Jobs, Restore, and Settings screens.
- Background operations with progress and cancellation.
- Rotating application logs and plain-English error guidance.

## Workflow

```mermaid
flowchart TD
    User[User] --> UI[SafeSync desktop UI]
    UI -->|Configure job or run backup| Service[Application service]
    Service --> Scheduler[Scheduler or manual run]
    Watcher[Optional file watcher] -. change event .-> Scheduler
    Sources[Selected source folders] --> Backup[Backup engine]
    Scheduler --> Backup
    Backup --> Snapshots[Versioned folder or ZIP snapshot]
    Snapshots --> Database[(SQLite history and file index)]
    UI -->|Choose snapshot and files| Service
    Service --> Restore[Restore engine]
    Snapshots --> Restore
    Restore --> Policy[Conflict policy: skip, keep both, or overwrite]
    Policy --> Destination[Restore destination]
    Service --> Settings[Settings store]
    Settings --> Preferences[JSON preferences]
```

## Screenshots

The screenshots below use synthetic sample files.

### Dashboard

![SafeSync dashboard showing backup status and recent activity](screenshots/dashboard.png)

### Backup Jobs

![SafeSync Backup Jobs screen](screenshots/backup-jobs.png)

### Restore

![SafeSync Restore screen showing a snapshot and selected files](screenshots/restore.png)

## Install and launch

Use Python 3.10 or newer:

```text
python -m pip install -r requirements.txt
python main.py
```

On Linux distributions that package Tk separately, install it first:

```text
sudo apt install python3-tk
```

The app sidebar provides Dashboard, Backup Jobs, Restore, and Settings.

### First backup and restore

1. In **Backup Jobs**, choose **New**, enter a name, add source folders, select
   a destination outside those sources, set retention/scheduling options, and
   save.
2. On **Dashboard**, select an enabled job and choose **Back Up Now**. Scheduled
   and real-time runs happen only while SafeSync is open.
3. In **Restore**, select the job and snapshot, check files, choose a conflict
   policy, and restore. Restores default to the original source folder; select
   a different destination when needed.
4. In **Settings**, choose the appearance and defaults for new jobs. Use
   **Open log folder** to view diagnostics.

Backup runs do not modify source files. A restore never overwrites an existing
file without the selected conflict policy.

## Data and logs

SafeSync stores its database, settings, and `logs` folder under the platform's
per-user application data directory:

| Platform | Data directory | Log file |
| --- | --- | --- |
| Windows | `%APPDATA%\SafeSync\` | `%APPDATA%\SafeSync\logs\safesync.log` |
| macOS | `~/Library/Application Support/SafeSync/` | `~/Library/Application Support/SafeSync/logs/safesync.log` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/SafeSync/` | `${XDG_DATA_HOME:-~/.local/share}/SafeSync/logs/safesync.log` |

Logs rotate at 2 MiB and retain three older files.

## Limitations

- Scheduled and real-time backups run only while SafeSync is open.
- There is no minimize-to-tray feature.
- Incremental folder snapshots hard-link unchanged files when supported.
  Filesystems such as FAT/exFAT that do not support hard links use a copy
  fallback, which can require more storage and time.
- PyInstaller builds are platform-specific; build on the operating system
  where the app will run.

## Known limitations / verified on

SafeSync has been built and smoke-tested on Windows 11 only so far. Linux and
macOS builds have not yet been built or tested.

## Troubleshooting

- **A folder or drive can't be found:** reconnect external storage and check
  the source and destination paths in **Backup Jobs**.
- **Permission denied:** confirm the current account can read the source and
  write to the backup destination.
- **A file is in use:** close the app that is using the file, then retry.
- **A drive is full:** free space or choose a destination with more capacity.
- **The app cannot start on Linux:** install Tkinter with
  `sudo apt install python3-tk`.
- **Need more detail:** choose **Settings → Open log folder**. SafeSync shows
  actionable summaries in the interface and keeps diagnostic details in its
  rotating log.

## Build a desktop executable

Install the runtime and development requirements (PyInstaller is included in
`requirements-dev.txt`):

```text
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
```

The direct one-file build command includes CustomTkinter's themes and assets:

```text
python -m PyInstaller --noconfirm --clean --onefile --windowed --name SafeSync --collect-all customtkinter main.py
```

Alternatively, use the included `SafeSync.spec`, which collects all
CustomTkinter data, binaries, and hidden imports and configures a one-file
windowed executable:

```text
python -m PyInstaller --noconfirm --clean SafeSync.spec
```

On Windows, the executable is `dist\SafeSync.exe`; on Linux, it is
`dist/SafeSync`. Build Windows releases on Windows and Linux releases on Linux.
PyInstaller does not cross-compile desktop executables between operating
systems. macOS packaging likewise requires building on macOS.

## Development and tests

```text
python -m pip install -r requirements-dev.txt
python -m pytest
```

The UI smoke tests skip when no graphical display is available.

## License

SafeSync uses the MIT License. Replace `[Copyright holder]` in `LICENSE` with
the copyright holder's name before distribution.
