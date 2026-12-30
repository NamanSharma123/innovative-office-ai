# Innovative Office AI

See the [offline development record](docs/MASTER-PROGRESS.md) for the updated ARM64 app, Windows per-user setup, Ubuntu DEB, phase checklist and remaining release gates. Use synthetic documents only.

Offline desktop office suite by [Innovative AI Solutions](https://innovativeais.com/). Proprietary software: see [LICENSE](LICENSE).

> **Status: unsigned internal alpha. Not for release or distribution.**
> PDF tools, text recognition, translation and the file locker work on the one Windows computer used for development.
> **Creating, opening and editing office documents is blocked** until LibreOffice's isolation is verified.
> No independent security assessment, certification or compatibility claim exists.

## What works today (Windows, one development computer)

| Area | State |
|---|---|
| Desktop application, dashboard, settings, recent files, background jobs, backup, storage clean-up | Works |
| PDF: view, merge, split, extract, rotate, reorder, compress, images, text, metadata | Works; files are parsed inside a Windows AppContainer |
| Text recognition (English, Hindi), to text, Word or Excel | Works; measured on generated pages only |
| English-Hindi translation (optional add-on) | Works; **quality is weak**, always have a person check it |
| Secure Locker (password encryption of one file) | Works; no independent cryptography review |
| Writer, Sheets, Slides, opening documents, macros | **Blocked in the product** (security gate) |
| Writing assistant and summaries | Not built |
| Licensing and signed updates | Partly built; no production key; updates are not installed |
| Linux | Not built or tested |
| macOS ARM64 | Native development started on `feature/macos-native`; no native window run, feature acceptance or release package yet |

Details and evidence status for each feature: [docs/FEATURE-VERIFICATION-MATRIX.md](docs/FEATURE-VERIFICATION-MATRIX.md).
Open blockers and next work: [docs/HANDOFF.md](docs/HANDOFF.md).

## Architecture

```
pywebview window (WebView2 on Windows; Cocoa/WebKit path in macOS development)
   |  authenticated loopback HTTP only
Django/DRF on Waitress  --  SQLite (settings, jobs, recent files)
   |  job queue
Worker processes, each limited by a Windows job object
   |-- PDF and picture parsing, Tesseract   (inside an AppContainer)
   |-- translation (CTranslate2)            (limited process, no AppContainer)
   `-- LibreOffice through UNO              (gated off for user documents)
```

The UI is React, TypeScript, Vite and Tailwind, built to static files that the local server serves from memory. The product is designed for local, offline operation; proof by packet capture on a clean computer has **not** been done. macOS uses a private app scheme to reach the authenticated loopback service while its native adapter is in development. Rust, Tauri and Electron are not used.

Design decisions: [docs/adr/](docs/adr/). Threat model (not yet approved): [security/threat-model/](security/threat-model/).

## Layout

| Folder | Content |
|---|---|
| `apps/backend` | Django service, document engine, job system |
| `apps/desktop` | Launcher and window |
| `apps/frontend` | React interface |
| `tests` | Unit, integration, security, engine, browser, native window and contract tests |
| `scripts` | Checks, packaging, diagnostics, QA and security test kits (developer tools, never shipped) |
| `requirements` | Hash-pinned Python lock files |
| `docs` | Specification, decisions, status, test guides |
| `security` | Threat model, internal reviews, SBOM |
| `third_party_licenses` | Licence texts of shipped dependencies |

## Get started

Full instructions, including the optional engines and model files: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

```powershell
$python = "<path to Python 3.14.10>\python.exe"
uv venv --python $python .venv
uv pip sync --python .venv\Scripts\python.exe --require-hashes --config-file requirements\uv.toml --only-binary :all: --no-binary proxy-tools --build-constraints requirements\build.lock requirements\runtime.lock requirements\dev.lock requirements\test.lock
Push-Location apps\frontend; npm ci --ignore-scripts; npm run build; Pop-Location
$env:PYTHONPATH = "apps\backend;apps\desktop"
.venv\Scripts\python.exe -m ioai_launcher
```

## Rules for changes

The product specification in [docs/specs/PRODUCT-CONTRACT.md](docs/specs/PRODUCT-CONTRACT.md) controls. See [CONTRIBUTING.md](CONTRIBUTING.md) and report security problems as described in [SECURITY.md](SECURITY.md).
