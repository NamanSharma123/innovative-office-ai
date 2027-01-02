# Cross-platform installed acceptance — release remains blocked

## Development checks before installation

Build the frontend with the locked dependencies. Run `python scripts/qa/portable_checks.py` and, with the locked runtime, `python scripts/qa/source_startup.py`. The latter uses a disposable profile and verifies service readiness, production settings, UI discovery and shutdown twice. This excludes GUI startup and isolation acceptance.

On a Linux graphical development host with GTK 3, WebKit2 4.1, Soup 3 and Python GI available to the locked interpreter, use an empty private test directory.

```sh
profile=$(mktemp -d "$HOME/ioai-gtk.XXXXXXXX") || exit 1
PYTHONPATH=apps/backend:apps/desktop .venv/bin/python -m ioai_launcher --linux-development --data-dir "$profile"
```

Use synthetic data only. Verify initial loading, authenticated local service status, navigation, keyboard focus, window resizing and clean exit. Record failures separately from the portable checks. This preview does not enable Linux document processing or editing.

The self-contained offline product must be built and tested on each supported native OS and architecture,
without developer prerequisites on the installed test machines. Windows x64, macOS Apple Silicon,
macOS Intel, and Ubuntu/Debian x64 are separate acceptance targets. A build is not evidence that the app
works, and this checklist is not a security assessment.

## First smoke check (after an installed candidate exists)

On a native development/test machine, use the locked development tools and a disposable test account.
Select the installed executable inside the candidate; do not test the source launcher instead.

```powershell
.venv\Scripts\python.exe scripts\qa\installed_platform_check.py "C:\path\to\installed\InnovativeOfficeAI.exe"
```

```sh
.venv/bin/python scripts/qa/installed_platform_check.py "$HOME/Applications/Innovative Office AI.app/Contents/MacOS/Innovative Office AI"
```

Linux uses the same command with its eventual installed native executable. No Linux package exists yet.
Use `--scratch-root` with an existing private local parent if the default temp location fails the
product's own private-directory checks. The checker requires the reported native platform to match,
mandatory code capabilities to exist, and installed `--check --isolation` to report ready, loopback service, DEBUG off, nonempty UI assets, both parser probes passing and clean shutdown. A
missing or blocked capability causes nonzero exit. The report always declares `release_ready: false`:
passing these prerequisites cannot establish release readiness.

## Required native work and acceptance

| Target | Implementation before acceptance | Native tests and evidence |
|---|---|---|
| Windows x64 | Preserve restricted existing editor; finish secure existing-file opening and release installer | Installed multi-document, all module/PDF/editor/recovery tests, second user, firewall/DNS/SMB capture, upgrade/rollback/uninstall; `scripts/check.ps1` |
| macOS ARM64 | Build new self-contained app; persistent isolated interactive LOK host, keyboard/IME, editor commands and secure open/import | `docs/platform/macos-final-native.md`, `tests.native.test_mac_workspace`, native shell/parser tests, GUI and round-trip checks; prove no sibling or system engine needed |
| macOS Intel | Native x64 runtime and pinned engine/OCR payloads plus adapters; do not reuse ARM64 artifacts or count Rosetta as Intel hardware | Same installed acceptance on Intel hardware |
| Ubuntu/Debian x64 | Native WebKitGTK shell, credential delivery, namespace/seccomp isolation, LOK host, offline DEB with runtime dependencies | Real native window and protected workers, protocol and resource checks, signed offline installer; no external office window |

On each target, create, open (only after protection approval), edit, save, close and reopen DOCX, XLSX,
PPTX and ODF in the same window; test multiple tabs, undo, Hindi input, formatting, formulas, slides, charts,
PDF Studio operations, OCR English/Hindi, offline translation, locker, recovery, licensing and signed updates.
Run all existing regression checks, including negative inputs and external-content probes, without weakening
gates or deleting failing/skipped tests. Test with networking disconnected; capture parent and child traffic
in a controlled lab. Verify installer architecture, cryptographic signature, licensing and bundled dependency
inventory. Keep real evidence tied to exact commit and artifact hashes.

## Evidence 30 December 2026

Linux source checks only: 13 portable Python tests, 4 direct TypeScript assertion groups and frontend
type-check passed. Vitest startup failed because the uploaded macOS node_modules had no Linux Rolldown
binding. Python 3.14, locked development/test dependencies and installed candidate binaries are unavailable
here. GTK 3 is present but WebKit2 4.1/4.0 introspection is absent. A bubblewrap network-namespace
preflight failed (NETLINK_ROUTE permission); do not substitute unrestricted workers. All installed native
checks, full regression, packet capture, signing/notarization, dependency redistribution review and
independent security review remain NOT RUN or open. See the platform matrix.
