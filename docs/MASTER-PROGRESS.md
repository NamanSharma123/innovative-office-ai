# Offline desktop development record

The [22-phase ledger](PHASE-ACCEPTANCE-CHECKLIST.md) records demonstrated operations on development machines. Previous estimates lack comparable denominators. A blank check can mean no compatible test environment. It does not prove missing code. No phase has cross-platform release acceptance.

## Source and package provenance

* Starting point `35dfa0b` on `feature/cross-platform-office`. The fetched main and develop tips were ancestors at the start.
* `3943c80` adds protected Mac assistant inference, editable starters, pinned history, the standalone formula route and validated live aggregate insertion. It also builds a DEB. Hosted [run 52733615992](https://github.com/NamanSharma123/innovative-office-ai/actions/runs/52733615992) passed on Windows and Ubuntu.
* `1295156` adds real PDF and AI UI checks, memory sampling, model provisioning and Windows preview setup. Ubuntu passed the native formula check. Windows setup failed to find Get-FileHash in its inherited module path.
* `9b34b99` uses Windows PowerShell's own module directory during the hosted install check. It also adds range validation, categories and session-only recent and favorite formulas. Sample rows and criteria are excluded from this list. The session ends on quit. The developer Mac archive Innovative-Office-AI-Suite-Development-arm64.dmg has SHA-256 `6ab9a18ba9d9db58063a78fbd7c319ff78c2f6ac2a0247bb0714a4a7c3e22f13`.
* The first Mac image at 3943c80 passed a disposable profile installation, upgrade and removal cycle on the build Mac. Its archive SHA-256 is `c9dcc378afcb6359fc4661275a4e787d1b837ec7ad716144fdacf543f505a52e`. Both images are ad hoc development builds.

## Measured functionality and evidence

* Phases 1–6, 11–14. macos_editor_window.py with --live drives Cocoa and WKWebView against the bundled UI and helpers with synthetic pickers. It checks the dashboard at 520 and 1220 points, formatted English and Hindi DOCX with table and image, automatic checkpoint and restore, worksheet switching and Hindi text, slide duplication, ordering, slideshow, export, pinning, gallery and builder. The native aggregate test reads back SUM(B2:B3) and the cached numeric value 30 from XLSX. Starter galleries and early ribbon functions do not establish Office format fidelity.
* Phases 7–10. The --offline run rotates two PDF pages, checks the original bytes, processes a generated English scan, exports TXT, DOCX and XLSX, translates both ways, tests an incorrect password and compares decrypted bytes. The native parser test separately asserts the Hindi OCR result भारत सरकार. The packaged worker regression suite passed 51 cases. An initial mixed-platform run had 16 failures. Eight PDF cases required pointing tests to the packaged worker. All 12 compatible PDF cases then passed. Five Windows plain-worker cases and three Windows engine export cases remain outside Mac validation.
* Phase 15. macos_local_assistant.py exercises the actual service using synthetic TXT and a disposable Keychain entry. Standard and Lite answered in 8.51 and 2.24 seconds in one successful run. Encrypted history, tamper rejection and cancellation passed. Memory admission can decline Standard on the 8 GB host. The --assistant window test separately verified Lite, TXT attachment, answer, new conversation and recall. No Mac Office attachment path is enabled.
* Phases 16–19. The Mac native run with disposable Keychain tests passed 50 tests and 37 subtests. Two test profiles under the same login were checked on each target. Independent OS accounts, external Office file acceptance, macro isolation and independent security signoff remain open. Neither editor macros nor customer Office files should be enabled by changing flags.
* Phases 20–22. See measurements below. There is no production signature, notarization, approved redistribution inventory, signed offline update or commercial release acceptance. Mac Intel is untested.

## Performance and offline evidence

One Apple Silicon development host. Sampled source-driven Cocoa sessions with the packaged workers using scripts/qa/macos_resource_sample.py. WebKit candidates are new same-user WebKit processes observed after baseline. RSS can count shared pages twice. Polling can miss short-lived processes and traffic. CPU is sampled process time. These are development observations only.

| Session | Peak process tree MiB | Peak including candidates MiB | WebKit candidates | CPU seconds | External peer observations |
|---|---:|---:|---:|---:|---:|
| Live editor | 1052.3 | 1270.4 | 3 | 29.3 | 0 |
| Processing | 405.5 | 562.8 | 3 | 8.4 | 0 |
| Lite assistant | 1301.6 | 1400.8 | 3 | 7.5 | 0 |

Observed action to UI condition in seconds with approximately 200 ms polling resolution. Writer 4.233, Sheets 2.422, Slides 3.021, return to Writer 0.204, rotate two pages 0.607, OCR 0.606, English to Hindi 1.414, Hindi to English 1.028, Lite answer 4.838. The newer executable completed two restricted outbound startup checks in 0.115 and 0.097 seconds of internal service initialization. These do not time a visible dashboard. Physical disconnection, OS-wide DNS and UDP evidence, exact helper attribution, battery impact, large workloads and clean-machine user journeys remain open.

## Operational limits

Use synthetic data and keep backups outside application folders. Use [desktop instructions](platform/OFFLINE-DESKTOP-PREVIEW.md) and [native acceptance](testing/native-platform-acceptance.md). Local screenshots, synthetic files and logs are kept out of the public branch. The build host has separate copies of the two model packs. A DMG by itself does not install AI weights.

## Suite update and setup evidence

Windows and Ubuntu completed their jobs on [run 52735306573](https://github.com/NamanSharma123/innovative-office-ai/actions/runs/52735306573). The macOS hosted job was queued at review. Both systems ran a real source-hosted WebView workflow through Home, deterministic SUM(B2:B50), Settings and shutdown. GTK repeated it after restarting with saved preferences. Windows passed setup, same-version reinstall with -Upgrade, startup and removal of a disposable preview. The Ubuntu runner built the archive and DEB, extracted the DEB and tested the executable. Package-manager installation on a clean disconnected Ubuntu PC remains pending. The Windows archives use PowerShell for setup. They do not include MSI or WebView2 provisioning.

The updated Mac build passed 164 UI tests and lint. The source Cocoa harness with the 9b34b99 bundle passed 91 live checks, 36 processing checks and 8 assistant checks. The spreadsheet test selects A2 on the Budget sheet, reads the SUM formula and checks the XLSX XML. It also tests session favorite reuse and clearing. Recovery was exercised on synthetic edits. One initial check looked at A1 after navigation. A2 was the saved formula cell. After the test corrected the selection both the display and file content passed. During native startup, the shared UNO service reports engine_missing on the Mac. The separate bundled LibreOfficeKit path is used for live editing.

The private Mac media contains 28 verified files including the DMG, both model packs and their notices. The SHA-256 of SHA256SUMS.txt on the build machine is 94c368cc2bacc707f06b16cb3c328d7ab3e9d3aa1ed890745244872e731d02e2. Hashes detect differences from the local reference. Production media requires independent signature and redistribution review.

## Remaining release gates

| Workstream | Evidence still needed |
|---|---|
| Implementation | Advanced editor commands, format round trips, richer PDF features, scalable document processing, persistent libraries and supported editor hosts on each target |
| Functional verification | Clean-profile packaged GUI journeys, physical keyboard, Hindi IME, assistive technology, interrupted workflows and compatibility corpus |
| Platform verification | Separate users on real Windows, Mac and Ubuntu devices, low-memory machines and isolated LAN/disconnected startup |
| Security | Separate independent document and macro isolation acceptance, complete network capture, key management and privacy review |
| Packaging | Offline runtime provisioning, signed installers, deterministic update and rollback, clean-machine restore and uninstall |
| Commercial release | Owner signing and notarization, license inventory and terms, authorized distribution, support review and manual release approval |

On the updated development app, a separate installed-worker check with both private add-ons passed. Standard took 9.48 seconds and Lite took 3.51 seconds with cancellation, history round trip and tamper refusal. The shared transport, API, job, storage and privacy regression group passed 199 tests with 10 Windows-specific skips on the Mac after installing the pinned schema tooling and regenerating the shared contract. Mac-only preview routes remain registered by the desktop URL configuration and are tested separately. They do not alter the cross-platform schema by generation host.

The measured development checklist totals 214 credited checks of 2,265 applicable platform operations. This deliberately conservative count describes available evidence for this iteration. It must not be interpreted as the percentage of product code implemented or the likelihood of release. Synthetic release evidence is local to the build machine. Re-run unsupported workflows on each target before changing their status.

### Additional acceptance checks

The --settings Cocoa workflow confirmed local readiness on Home and saved Crystal White, Aurora Midnight and System preferences in a disposable profile. Diagnostics refreshed, the database backup job completed, and the backup passed SQLite integrity_check. Macro Manager displayed its disabled policy. No macro was executed. The updated live spreadsheet test checked SUM, AVERAGE, MIN, MAX, COUNT and COUNTA against two synthetic data rows. It selected a different cell for each aggregate and compared each saved Excel formula with the cached value at that same address using openpyxl. Results were 30, 15, 10, 20, 2 and 2. This complements the live UI test and does not demonstrate support for arbitrary spreadsheet functions.

The Windows setup archive from run 52735306573 has SHA-256 6b15c2a64b1758b8d70084da4b280c27046b3692cecff8b08381cda247ce425f. The Ubuntu DEB is 25289c47cc0f87d858e7fb88c8faa9f2f4e83decaf6ed435ea699dc46386f463 and the tarball is 5f61ce57eae923ccfe0cf6fd3ce146474d88887fa22388fa72c1911cec0499a4. Verify checksums before extracting. These binaries correspond to 9b34b99. Later test and documentation commits do not retroactively change their provenance.

### Final package rerun

The final Suite DMG passed disposable fresh install, upgrade from the preceding Master Dev version, shutdown and program removal with a retained profile marker on the development Mac. The full ARM64 native rerun passed 50 cases and 43 subtests. The packaged processing group passed 51 tests. The --settings workflow now includes template search, a budget spreadsheet edit with a recalculated SUM, and a five-slide training presentation with a Hindi title. The XML checks found both the saved budget formula and edited amount, and the first and fifth slides with the edited first title. This brings that run to 22 recorded checks. Local evidence includes 32 native WebView captures and 12 synthetic files. Native dialog selection was automated with synthetic paths. These records do not substitute for manual file picker or clean-machine verification.

[Hosted verification at 39c537f](https://github.com/NamanSharma123/innovative-office-ai/actions/runs/52736422684) passed 80 additional shared backend checks on each of Windows x64 and Ubuntu x64 after packaging. Both native navigation checks and archive jobs also passed. The macOS hosted job was still queued at the time of the report.
