# Contributing

> Draft for the owner's review.

This is a private, proprietary repository. Contribute only if Innovative AI Solutions has authorised you; by contributing you agree that the work belongs to Innovative AI Solutions on the terms of your engagement.

## Before you start
- Set up with [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
- Read [docs/HANDOFF.md](docs/HANDOFF.md) and the parts of [docs/specs/PRODUCT-CONTRACT.md](docs/specs/PRODUCT-CONTRACT.md) that apply (line map: `docs/specs/INDEX.md`). The contract and its addenda control.

## Workflow
- Work on a branch from `develop`; open a pull request into `develop`. No force pushes to shared branches.
- One bounded change per pull request, with its tests.
- Run `.\scripts\check.ps1` and report each result as PASS, FAIL or NOT RUN. A skipped test is not a pass.
- Update the feature matrix, `docs/progress.md` and `docs/tasks.md` when a feature's state changes. Implemented, Working and Verified are separate: never infer one from another.

## Hard rules
- Stack: Python, Django/DRF, Waitress, React/TypeScript/Vite/Tailwind, pywebview, SQLite, LibreOffice/UNO. No Rust, Tauri or Electron.
- The shipped product is offline: no telemetry, cloud fallback, remote fonts, scripts or images.
- No new dependency, plugin or tool without approval and a licence and compatibility check. Pin versions and hashes.
- Every new trust boundary needs negative tests and a threat-model update.
- No fake successes, sample "results" presented as real, or compliance claims (VAPT, RITES, GeM, ISO, Microsoft compatibility) without evidence.
- **Never commit:** keys, passwords, tokens, signing material, customer or personal documents, recovery files, logs, model weights, installers or third-party binaries.

## If you commit a secret by mistake
Tell the owner immediately and revoke the secret. Deleting the file does not remove it from history.
