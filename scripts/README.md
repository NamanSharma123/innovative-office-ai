# scripts: developer tools

Nothing here is shipped. The first lines of each file say how to run it.

| Folder | What it is for |
|---|---|
| `check.ps1` | Every available check in one run (Windows) |
| `dev/` | Setup: language files, the LibreOffice engine, rights for running from source. `diagnose_*` finds out why a worker does not start |
| `packaging/` | Builds the applications and installers |
| `qa/` | Checks in the real window and of the installed application |
| `diagnostics/` | License list, component list, search for secrets |
| `security/` | Test kits for a lab: second user account, firewall, hostile documents |
| `assets/` | Draws the pictures of the templates |
| `experiments/` | Trials that the decisions in `docs/adr/` refer to. Not product code |

## packaging/

| System | File |
|---|---|
| Mac | `build_macos_app.py`, then `macos_development_dmg.sh` or `macos_development_media.sh` |
| Windows | `windows_setup.py` (setup program), `windows_kit.py` (offline kit), `alpha/` and `build_alpha.py` (older package) |
| Ubuntu | `desktop_preview.py` (package), `ubuntu_offline_kit.py` (offline kit) |
| All | `package_inventory.py`, `macos_inventory.py` (what is inside), `make_icon.py` |

## qa/

| Name | What it checks |
|---|---|
| `editor_tour.py` | The steps in the real window, shared by Windows and Ubuntu |
| `windows_*.py` | The window, the editors and the offline installation on Windows |
| `linux_*.py`, `ubuntu_*.py` | The same on Ubuntu |
| `macos_*` | The window, packaged application, speed and updates on the Mac |
| `installed_*` | An installed application, mostly on Windows, with a person's rights |
| `desktop_resources.py`, `cold_files.py` | Start time, memory and processor use |
| `*_dev_mode.py` | One part of the application, run from source |
| `assistant_*`, `model_compare.py` | The writing assistant (on hold) |
| `collaborator/`, `vm/` | Tests that another person runs on another computer |
