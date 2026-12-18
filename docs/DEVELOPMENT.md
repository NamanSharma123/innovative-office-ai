# Development setup

Verified on **one** Windows 11 x64 computer that was set up over time. A setup from a clean computer or a fresh clone has **not** been tested: please record what is missing. Linux is not supported. macOS native development is in progress on `feature/macos-native`; the steps below are a proposed setup from the existing hash-pinned Python locks, not a verified macOS installation.

Installing tools needs internet access. The product itself must not.

## 1. Prerequisites
| Tool | Version used | Needed for |
|---|---|---|
| Python x64 (python.org) | 3.14.10 (do not use older 3.14 patches) | everything |
| uv | 0.12.3 | Python environments |
| Node.js | 24.19.0 | interface |
| WebView2 runtime, .NET Framework | current | the window |
| LibreOffice, in `Program Files` | 26.8.3 | engine tests |
| Tesseract, in `Program Files` | 5.4.0 | recognition |

## 2. Install
From the repository root, in PowerShell:
```powershell
$python = "<path to Python 3.14.10>\python.exe"
uv venv --python $python .venv
uv pip sync --python .venv\Scripts\python.exe --require-hashes --config-file requirements\uv.toml --only-binary :all: --no-binary proxy-tools --build-constraints requirements\build.lock requirements\runtime.lock requirements\dev.lock requirements\test.lock
Push-Location apps\frontend
npm ci --ignore-scripts
npm audit signatures
Pop-Location
```

### macOS ARM64 development (not yet verified)

The native launcher uses the existing Python runtime lock, including the Darwin-marked PyObjC Cocoa and WebKit bindings. This source setup does not install LibreOffice, Tesseract, OCR language data or offline translation packs, and it does not produce a signed `.app`. Python 3.14.10 is required by the project; install/use that exact ARM64 interpreter before running these commands. Dependency installation is intentionally not performed by the macOS implementation task without approval.

From the repository root in zsh:

```sh
uv venv --python 3.14.10 .venv
uv pip sync --python .venv/bin/python --require-hashes --config-file requirements/uv.toml --only-binary :all: --no-binary proxy-tools --build-constraints requirements/build.lock requirements/runtime.lock requirements/dev.lock requirements/test.lock
cd apps/frontend
npm ci --ignore-scripts
npm audit signatures
cd ../..
npm --prefix apps/frontend run build
PYTHONPATH=apps/backend:apps/desktop .venv/bin/python -m ioai_launcher
```

The Cocoa/WebKit adapter has policy tests, but no native window has been launched on macOS yet. Do not use this section as evidence of macOS support or release readiness; record the environment and acceptance evidence in `docs/progress.md` after testing.

### Optional: keep temporary files and test data off the system drive
```powershell
.venv\Scripts\python.exe -I scripts\dev\dev_storage.py init D:\InnovativeOfficeAI_Data
. .\scripts\dev\storage.ps1      # check.ps1 does this itself; set IOAI_DEV_ROOT for another folder
```
`dev_storage.py usage <root>` measures; `dev_storage.py clean <root>` previews old leftovers and `--apply` removes them.

### Needed for PDF and recognition when running from source
```powershell
.venv\Scripts\python.exe scripts\dev\grant_parser_runtime.py
```
This **changes file permissions on your computer**: it adds one read-and-execute entry, for a capability only this product's containers hold, to the project's Python, its packages and `apps\backend`. Without it the application refuses PDF and picture files.

## 3. Files that are not in Git
The application loads each only if its SHA-256 matches the value in the source. `<data>` is `%LOCALAPPDATA%\InnovativeOfficeAI`, or `IOAI_DATA_DIR` if set.

**Hindi recognition data:** `hin.traineddata` from `tesseract-ocr/tessdata_fast` 4.1.0 (Apache-2.0; hash in `apps/backend/engine/ocr.py`). Place it in `<data>\language-data\`. For packaging, keep it with its `LICENSE` in the folder named by `IOAI_LANGUAGE_DATA`.

**Translation models:** sources, licences and archive hashes are in [adr/0007-offline-translation.md](adr/0007-offline-translation.md). For each direction, extract the archive to a new empty folder, then:
```powershell
.venv\Scripts\python.exe -I -m ctranslate2.converters.opus_mt --model_dir <extracted> --output_dir <data>\translation-models\<en-hi or hi-en> --quantization int8
```
Copy `source.spm`, `target.spm`, `LICENSE` and `README.md` from the extracted folder into the output folder. Whether a second computer produces byte-identical files has not been tested; if the application does not offer a direction, get the converted files from a maintainer. For tests and packaging set `IOAI_TRANSLATION_MODELS` to the folder holding `en-hi` and `hi-en`.

Without these files the related tests report NOT RUN (skipped). Some build and test defaults point at `D:\InnovativeOfficeAI_Data`; use the variables above.

## 4. Run
```powershell
Push-Location apps\frontend; npm run build; Pop-Location
$env:PYTHONPATH = "apps\backend;apps\desktop"
.venv\Scripts\python.exe -m ioai_launcher
.venv\Scripts\python.exe -m ioai_launcher --check --data-dir "$env:TEMP\ioai-check"   # start and stop self-check
```
One instance per data folder.

## 5. Check
```powershell
.\scripts\check.ps1
```
Runs Ruff, mypy, ESLint, Vitest, the frontend build, pytest with coverage (minimum 85%) and a pattern-based secret scan. Takes about 30 minutes. Evidence goes to `reports\checks\<UTC>\` (not committed). The tests open the real window, a file dialog, headless Edge and LibreOffice windows: **do not type while they run**.

This is not the security gate. ZAP and Gitleaks have not been run.

Quick loop:
```powershell
$env:PYTHONPATH = "apps\backend;apps\desktop"
.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q --no-cov tests\unit tests\security
Push-Location apps\frontend; npm run typecheck; npm run lint; npm run test; Pop-Location
```

## 6. Common tasks
- **API changed:** from `apps\backend`, with `DJANGO_SETTINGS_MODULE=config.settings.schema`:
  `..\..\.venv\Scripts\python.exe manage.py spectacular --validate --fail-on-warn --file ..\..\docs\api\openapi.yaml`
- **Python dependency:** edit `requirements\<group>.in`; inside `requirements\`:
  `uv pip compile <group>.in --config-file uv.toml --generate-hashes --universal --python-version 3.14 -o <group>.lock`
  then `scripts\diagnostics\audit_locks.py`, `license_inventory.py` and `sbom.py`. Check licence and compatibility **before** adding anything.
- **Package (unsigned, internal only):**
  ```powershell
  uv venv --python $python .venv-packaging
  uv pip sync --python .venv-packaging\Scripts\python.exe --require-hashes --config-file requirements\uv.toml --only-binary :all: --no-binary proxy-tools --build-constraints requirements\build.lock requirements\runtime.lock requirements\packaging.lock
  .venv-packaging\Scripts\python.exe scripts\packaging\build_alpha.py
  .venv\Scripts\python.exe scripts\packaging\verify_alpha.py build\alpha\InnovativeOfficeAI-0.1.0-alpha-win64.zip
  ```
  Notes and limits: `scripts\packaging\alpha\README-ALPHA.txt`.

Developer tooling (`.claude`, `.ccusage`, `tools`, `scripts\qa`, `scripts\diagnostics`) must never be packaged.
