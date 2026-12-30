# Offline desktop development builds

Use synthetic files on test machines. Build services download dependencies and assemble the archives. Copy the archive and SHA256SUMS.txt to the target computer using trusted removable storage. Check the archive against the digest from the trusted build before extracting it. No GitHub login, development server or cloud account is part of desktop startup.

## Running a preview

* Windows x64 requires WebView2. Extract the ZIP to a local folder. Use Start-Office.cmd where supplied to keep the preview under %LOCALAPPDATA%\\InnovativeOfficeAI-Preview. Earlier archives require an explicit data folder. In PowerShell, run `& .\\InnovativeOfficeAI.exe --data-dir "$env:LOCALAPPDATA\\InnovativeOfficeAI-Preview"`. Respect local application control and signing policies.
* Ubuntu 24.04 x64 requires GTK 3 and WebKitGTK 4.1. Extract the tar.gz with permissions preserved and run `./start.sh` inside InnovativeOfficeAI. GTK stores synthetic test settings in ~/.ioai-gtk-preview across restarts. The browser session is ephemeral. Earlier ioai-development folders stay untouched. Only local ext2/3/4, xfs, btrfs, f2fs and zfs mounts with readable procfs mount information are accepted.
* On the development Mac, launch the installed ARM64 app with the existing dedicated profile using the command below.

```sh
open "$HOME/Applications/Innovative Office AI Offline Desktop.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-OfflineDesktop"
```

Windows and Ubuntu development archives omit the office engine, OCR language files, translation packs and AI weights. They are unsuitable for end-user rollout. The Mac development package is separate.

## Shared laptops

Give each person their own OS login. Keep private application data on a local disk under that login. Do not place the database on a shared drive or give multiple people a common IOAI_DATA_DIR. Separate folders within one login do not protect people from each other. Keep settings and recovery data out of the installer. Do not copy an initialized profile as part of fleet deployment.

## Acceptance boundary

Run `python scripts/qa/profile_checks.py "/absolute/path/to/executable"` from the project environment. It starts two disposable profiles twice each, verifies the local service, and uses the source settings and recovery helpers to check distinct synthetic markers. The markers contain no Office content. The test covers database persistence and file separation within one OS account. The source window test in scripts/qa/preview_window.py additionally requires the authenticated service indicator, Settings navigation and clean exit on Windows and Ubuntu.

Before deployment test a disconnected clean computer for each platform, two real OS accounts with denied cross-account access, simultaneous logins, upgrade and uninstall with data preservation, crash recovery, protected document processing, native helper network isolation and complete module operation. Complete licensing and signing review before redistribution. Keep external Office documents and macros gated.
