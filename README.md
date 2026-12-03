# Innovative Office AI
Offline desktop office suite by Innovative AI Solutions. **Early development: no office features work yet.**
Specification: `docs/specs/PRODUCT-CONTRACT.md`. Status: `docs/progress.md`, `docs/tasks.md`.

## Developer setup (Windows; verified on one Windows 11 x64 machine, not yet from a clean one)
Linux and macOS setup is not yet verified.

Prerequisites: Python 3.14.10 x64 from python.org (do not use older 3.14 patches), uv, Node.js 24, WebView2 runtime, .NET Framework, and LibreOffice 26.8.3 for engine work. Installs need internet access; the product itself must not.

From the repository root in PowerShell:
```powershell
$python = "<path to Python 3.14.10>\python.exe"
uv venv --python $python .venv
uv pip sync --python .venv\Scripts\python.exe --require-hashes --config-file requirements\uv.toml --only-binary :all: --no-binary proxy-tools --build-constraints requirements\build.lock requirements\runtime.lock requirements\dev.lock requirements\test.lock
Push-Location apps\frontend
npm ci --ignore-scripts
npm audit signatures
Pop-Location
```

## Run
Windows only. Build the UI first, then open the window from the repository root:
```powershell
Push-Location apps\frontend; npm run build; Pop-Location
$env:PYTHONPATH = "apps\backend;apps\desktop"
.venv\Scripts\python.exe -m ioai_launcher
```
Headless start/stop self-check:
```powershell
.venv\Scripts\python.exe -m ioai_launcher --check --data-dir "$env:TEMP\ioai-check"
```
Data is kept in `%LOCALAPPDATA%\InnovativeOfficeAI` (`db`, `logs`, `backups`, `tmp`); only one instance per data folder can run. Creating documents needs LibreOffice 26.8.3 installed in a folder ordinary users cannot change. A new document opens in LibreOffice's own window, which stays open when this application closes; LibreOffice preferences are not kept between launches. Opening existing files is temporarily turned off. The dashboard shows which features are not available. `--ui-dir` selects another compiled UI folder.
## Checks
```powershell
.\scripts\check.ps1
```
The native and browser tests open the real window briefly, operate its file dialog and use headless Edge; do not type while they run. They also open LibreOffice windows briefly. Runs Ruff, mypy, ESLint, Vitest, the frontend build (with `tsc`), pytest with coverage and a pattern-based secret scan. Evidence goes to `reports\checks\<UTC>\`. This is not the security gate: SAST, SCA, Gitleaks, SBOM and API scanning are P1-13.

After changing the API, regenerate the schema from `apps\backend` with `DJANGO_SETTINGS_MODULE=config.settings.schema`:
`..\..\.venv\Scripts\python.exe manage.py spectacular --validate --fail-on-warn --file ..\..\docs\api\openapi.yaml`

Runtime probes: `.venv\Scripts\python.exe scripts\diagnostics\runtime_check.py` (briefly opens a window). For UNO see the header of `scripts\diagnostics\uno_probe.py`.

## Layout
See `docs/implementation-plan.md`. Folders are created only with real content.
Developer tooling (`.claude`, `.ccusage`, `tools`, `scripts\diagnostics`) must never be packaged.

## Development storage (optional)
Keeps temporary files, test workspaces, caches and development app data off the system drive. Create a root once:
`.\.venv\Scripts\python.exe -I scripts\dev\dev_storage.py init D:\InnovativeOfficeAI_Data`
Then dot-source `. .\scripts\dev\storage.ps1` (check.ps1 does it itself). Another location: set `IOAI_DEV_ROOT`.
`dev_storage.py usage <root>` measures; `dev_storage.py clean <root>` previews old test leftovers, `--apply` removes them.
The product itself reads only `IOAI_DATA_DIR`; without it, the usual per-user folder of each OS is used.

## Internal alpha package (unsigned)
`npm run build` in `apps/frontend`, then `.\.venv-packaging\Scripts\python.exe scripts\packaging\build_alpha.py`.
Install notes and limits: `scripts/packaging/alpha/README-ALPHA.txt`.
