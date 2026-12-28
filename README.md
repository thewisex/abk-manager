# ABK Manager

ABK Manager is a PyQt6 desktop control panel for the separate Auto Backup Daemon project. It lets a user configure watched paths, inspect backup status, control the daemon's per-user systemd service, view backup information, and request supported restore operations.

## Project introduction

This repository contains the graphical manager, its desktop launcher, and helper scripts. It does **not** contain the `backup_watcher` backend; the GUI imports that module from a fixed external directory.

## What it does

The application reads and updates the configuration used by Auto Backup Daemon. It can create an initial config, add or remove watched files and folders, display status and history summaries, set polling/settle intervals and Git backup settings, invoke `systemctl --user` for the daemon service, open the config/backup folders, and call the backend's restore helpers.

## Why it was developed

The GUI provides a desktop alternative to editing the backup daemon's JSON configuration and issuing its service commands manually.

## Objectives

- Make watched paths and backup status visible in one window.
- Provide controls for common configuration, service, and restore tasks.
- Reuse the backend's configuration and restore code rather than implement a second backup engine.

## Key features

- PyQt6 tabs and status cards for watched paths, files, service state, and settings.
- Create, add, and remove watched paths through file/folder dialogs.
- Start, stop, and restart `auto-backup-daemon.service` as a user service.
- Display configuration and backup locations and ask the backend to restore the latest or a deleted item.
- Configure polling interval, settle time, and an optional Git remote and branch.

## How it works

At startup, `abk_manager.py` adds `/home/test/Projects/auto_backup_daemon` to Python's import path and imports `backup_watcher` from there. The GUI uses the backend's `DEFAULT_CONFIG_PATH`, config builder, status reporter, restorer, and JSON writer. Service actions invoke `systemctl --user`; they do not install or create the daemon service.

## Real-world applications

Use the manager on a Linux desktop to operate a personal file-watching backup service and inspect or restore files it has recorded. It is not itself a backup daemon and does not provide cloud storage.

## Who can use it

It is for a desktop user who already has Auto Backup Daemon installed and configured, and who can run its per-user systemd service. A user without that backend cannot run this GUI as-is.

## Technology stack

- Python 3 and PyQt6
- `backup_watcher` from the separate Auto Backup Daemon repository
- User-session `systemctl` and `xdg-open`
- JSON configuration handled by the backend

## System requirements

- Linux with a graphical desktop session, Python 3, and PyQt6.
- The Auto Backup Daemon source/backend at the path expected by `abk_manager.py`.
- A configured per-user `auto-backup-daemon.service` for service controls to work.
- `systemctl` and, for opening paths from the GUI, `xdg-open`.

## Installation

### Prepare the backend

The current source has this fixed backend path: `/home/test/Projects/auto_backup_daemon`. For the code to import its backend without modification, `backup_watcher.py` must be present there. If that directory does not already exist, clone the backend to this path:

```bash
mkdir -p /home/test/Projects
git clone https://github.com/thewisex/auto-backup-daemon.git \
  /home/test/Projects/auto_backup_daemon
```

Do not run the clone command over an existing directory. Inspect an existing backend checkout and preserve its changes.

If your account or backend location differs, update `BACKEND_DIR` in `abk_manager.py` before running the manager. The backend must also be installed and its user service configured; this GUI repository does not perform that setup.

### Install the GUI dependency and get this project

On Kali/Debian, install the distribution package:

```bash
sudo apt update
sudo apt install -y python3-pyqt6 git
git clone https://github.com/thewisex/abk-manager.git ~/abk-manager
cd ~/abk-manager
```

Run the app directly:

```bash
python3 abk_manager.py
```

### Optional menu installer

`install-abk-manager.sh` and `run-abk-manager.sh` contain fixed `/home/test/Documents/Program/personal/...` paths. They are only suitable for that exact layout; inspect and adjust those paths before using the scripts elsewhere. The installer copies the `.desktop` file and icon into the user's application data directory.

## Getting started

First install and configure Auto Backup Daemon. Then launch `abk_manager.py`. If no daemon config exists, use **Create Config** and choose the first file or folder to watch. Refresh the window after external config or service changes.

## Step-by-step usage

1. Launch the manager from a terminal so Python or Qt errors are visible.
2. Select **Create Config** if the backend reports that no config exists; choose an initial watched folder.
3. Use **Add Folder** or **Add File** to add paths. Select an entry and choose **Remove Selected** to stop watching it.
4. Open **Settings**, adjust polling and settle seconds if needed, and optionally enter a Git remote and branch for the backend's Git backup feature.
5. Save settings, then restart the user service so the daemon can apply the updated config.
6. Use **Start Service**, **Stop Service**, or **Restart Service** to control the existing user unit. Check the service status shown in the manager.
7. Review backup status and history. Select the relevant watched path or deleted item before requesting a restore.
8. Use **Open Config** or **Open Backup Store** to inspect those locations with the desktop's configured opener.

Restores write files to the paths reported by the backend. Review the selected source and destination before confirming a restore.

## Practical examples

- Add a documents folder, save the configuration, and restart the service; the backend then watches that path.
- When a watched file is missing, select its watched path and use **Restore Latest** to ask the backend to restore its latest available version.
- Configure an SSH Git remote and branch in settings if you want to use the backend's optional Git backup. The manager only records the settings; the backend performs the backup.

## Project structure

```text
abk-manager/
├── abk_manager.py          # PyQt6 manager; imports the external backend
├── abk-manager.desktop     # Application-menu entry
├── abk-manager.svg         # Menu icon
├── install-abk-manager.sh  # Copies menu entry/icon (contains fixed source path)
├── run-abk-manager.sh      # Chooses an interpreter (contains fixed source paths)
└── README.md
```

## Configuration

The manager reads and writes the config at `DEFAULT_CONFIG_PATH` exported by `backup_watcher`; the exact location is defined by the backend. The GUI exposes watched paths, polling interval, settle time, Git remote URL, and branch. Use **Open Config** to locate the active file.

The code currently hard-codes `BACKEND_DIR` as `/home/test/Projects/auto_backup_daemon`. The desktop entry and both shell helpers also contain fixed paths under `/home/test/Documents/Program/personal/`. These are source-level paths, not portable settings.

## Troubleshooting

- **`ModuleNotFoundError: backup_watcher`:** Install/clone Auto Backup Daemon at the `BACKEND_DIR` path, or edit that constant to the backend's actual location.
- **`ModuleNotFoundError: PyQt6`:** Install `python3-pyqt6` for the same Python interpreter used to launch the GUI.
- **Service buttons fail:** Check that the backend installed `auto-backup-daemon.service` for the current user, then inspect `systemctl --user status auto-backup-daemon.service`.
- **Menu item or launcher points to a missing path:** Correct the fixed paths in the desktop file and scripts for your checkout before installing.
- **Restore or config operation reports an error:** Read the message, verify the backend config and backup store, and keep a separate copy of important files before retrying.

## Security considerations

The manager can change watched paths, invoke the user service, and restore files. Only configure paths and remotes you trust. Git backup can copy watched data to the configured remote; do not use a public remote for private files. Prefer SSH/credential-helper authentication and never put a password or access token in the remote URL or JSON config. The GUI runs as the current user and calls `systemctl --user`; it does not request root privileges.

## Current limitations

- The backend import path and menu/launcher paths are hard-coded for one filesystem layout.
- The backend and its systemd unit are required but are not bundled in this repository.
- Service control is limited to the named per-user unit.
- The manager does not itself run the watcher or upload backups.

## Future roadmap

No roadmap is published. Proposals can be filed as issues; they should distinguish GUI changes from backend changes.

## Contributing

Open an issue or submit a focused pull request. Include the Linux distribution, Python and PyQt6 versions, backend path/service setup, reproduction steps, and sanitized error output. Do not include real backup data, tokens, or remote URLs containing credentials.

## License

No `LICENSE` file is present. Do not assume permission to redistribute or modify the code; obtain permission from the applicable copyright holder.

## Author and maintainer

Maintainer: [thewisex](https://github.com/thewisex). See repository history for recorded changes.
