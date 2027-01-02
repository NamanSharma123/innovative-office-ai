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

## Current offline development builds

The [evidence ledger](../MASTER-PROGRESS.md) identifies the package revisions. Preserve original documents, back up critical data and quit before switching versions. Development media is restricted to synthetic files. Do not bypass OS security controls to run an unsigned package.

### Mac ARM64

Double-click the app for the default profile. For the isolated test copy installed on the build Mac, use the dedicated profile every time.

```sh
open "$HOME/Applications/Innovative Office AI Master Dev.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-MasterDev"
```

Use Writer, Sheets or Slides to create a document. Use File to save a new copy. Reopen supported app exports through the editor. To test a sum in Sheets, enter 20 and 10 in B2 and B3. Select an empty cell elsewhere, choose Formula Builder and set the last row to 3. Choose Build formula, then Insert into active cell. The result should be 30. Inline insertion accepts six simple single-column aggregates. Conditional expressions must be copied separately. Favorites and recent formulas last for the session. Recent document pins persist in the local profile. A pin is a history entry and carries no file-opening permission.

For administrators preparing development media on a configured build Mac, run this from the source root. The destination must be new and private. The script does not connect to a download service.

```sh
bash scripts/packaging/macos_development_media.sh \
  "$PWD/build/Innovative-Office-AI-Suite-Development-arm64.dmg" \
  "$HOME/Library/Application Support/InnovativeOfficeAI" \
  "$HOME/Library/Application Support/InnovativeOfficeAI-DevMedia"
```

Keep permissions when copying the add-ons. The app checks hashes, refuses linked components and expects private folders. Standard supports the full task menu subject to available memory. Lite handles summaries and document questions. Use TXT attachments only. If the model is declined, close other memory-intensive apps or use Lite for reading. The history key belongs to the local account. Copying encrypted conversation files alone does not migrate the key.

### Windows and Ubuntu

Newer Windows preview archives include a per-user Install.ps1 and Uninstall.ps1. Use the scripts only if permitted by local execution policy. Quit before reinstalling with -Upgrade. Keep personal documents outside the installation tree. Earlier portable ZIPs contain Start-Office.cmd directly. Do not use preview installers to update an alpha installation.

The Ubuntu 24.04 amd64 DEB installs under /opt/innovative-office-ai-preview and registers a desktop entry. It requires local GTK 3, WebKitGTK 4.1 and GObject introspection packages. Use the system package manager only with administrator approval and dependencies available offline. For a portable test extract the tarball and run ./start.sh. Test configuration stays in ~/.ioai-gtk-preview. Keep it when removing the program to retain settings.
