# Feature verification matrix

See the [offline development record](MASTER-PROGRESS.md) for the updated ARM64 app, Windows per-user setup, Ubuntu DEB, phase checklist and remaining release gates. Use synthetic documents only.

**2027-01-01 PDF, Recent files, Locker and Formula Builder on Windows and Ubuntu.** Implemented: PASS for the operations credited in the ledger, and a parser sandbox for Linux. Working: NOT RUN in an installed application on either system for this change. Verified: automated tests on hosted x64 runners, run 53097800106, 0 failed. Independent review NOT DONE.

**2027-01-01 Recognition and translation on Windows.** Implemented: PASS for text; whole-document translation is off on Windows. Working: NOT RUN in an installed application for this change. Verified: automated tests with the real Tesseract and models on a hosted runner, run 53099962849, 53 passed.

**2027-01-01 Live Writer, Sheets and Slides on Ubuntu.** Implemented: PASS for the operations credited in the ledger. Working: PARTIAL, the tour and performance parts passed in the real GTK window on a hosted runner; the live and settings parts failed there on clicks the checks made while the editor was busy, and the corrected checks are NOT RUN on Ubuntu. Verified: automated engine tests (95 passed, 3 skipped) and the offline installation (16 of 16) on hosted runners. The window of the installed package, a physical computer and a Hindi keyboard are NOT RUN.

**2027-01-01 Live Writer, Sheets and Slides on Windows.** Implemented: PASS for the operations credited in the ledger (ADR 0014). Working: PARTIAL, run from source in the real application window on a hosted runner (198 of 200 steps); the installed package with this engine is NOT RUN. Verified: PARTIAL, engine tests 105 passed, 4 failed, 3 skipped (run 53124694035); crash recovery, full screen and removal of temporary files are not verified. The earlier embedded editor (ADR 0009) stays in use when this engine is not packaged.

**2027-01-01 Recognition on Ubuntu.** Implemented: PASS from source. Working: NOT RUN in an installed application. Verified: automated tests with Ubuntu's Tesseract on a hosted runner, run 53102864903, 54 passed.

**2026-12-31 Performance on ARM64.** Implemented: PASS for all 38 listed operations. Working: PARTIAL, start, module changes, typing and page changes were timed in the packaged application or the real window; wheel scrolling was checked by DOM and engine tests only. Verified: development measurements on one Apple M1, see `docs/benchmarks/baseline.md`; no restart of the Mac, battery run-down, Intel or 4 GB machine.

**2027-01-01 Signed licences, updates and guides.** Implemented: PASS for the checks, with no production key. Working: PARTIAL, the licence panel was opened in the Mac window; no real licence or update can be imported. Verified: PASS with throwaway test keys on all three systems. Guides: written, names checked, human review NOT RUN.

**2027-01-01 Windows setup program.** Implemented: PASS, except file associations (ADR 0003). Working: PARTIAL (run 53144722517, hosted computer, its network closed): installs, repairs, upgrades, refuses an older version and removes; the installed window, PDF, recognition and the three editors work; installed translation FAILS. Verified: PARTIAL; not on a clean computer, not without the WebView2 Runtime, unsigned.

**2027-01-01 Printing from PDF Studio on Windows and Ubuntu.** Implemented: PASS. Working: PASS in the real window on hosted computers. Verified: PASS for one sample page, printed to a file and read back (runs 53167410950 and 53167411105); no paper printer was used.

**2027-01-01 Office to PDF on Windows and Ubuntu.** Implemented: PASS. Working: PASS on both, on hosted computers. Verified: PASS on both for one Word document read back (runs 53170835702 and 53170835791).

**2027-01-01 Printing from the editors on Ubuntu.** Implemented: PASS. Working: PASS in the real GTK window on a hosted runner (the system's dialog opened and was cancelled). Verified: PARTIAL, the same job printed to a file was not blank (run 53128230583); paper printing NOT RUN.

**2026-12-31 Writer, Sheets and Slides on ARM64.** Implemented: PASS for every listed operation except legacy formats (04.83, 05.79), which stay blocked by ADR 0003. Working: PARTIAL, tabs, panels, dialogs, presenter view, audio and full screen were opened in the real Mac window (58 of 58 steps); most commands were not clicked there. Verified: PARTIAL, by files the packaged engine saved (see `docs/progress.md`). Windows, Ubuntu, clean machine, video in the window, paper printing and independent review were NOT RUN.

**2027-01-02 Windows editor and Ubuntu settings (6a97fcf).** Implemented: PASS. Working and Verified on hosted Windows: editor isolation, sound and video in slides, entrance animations, application icon; on hosted Ubuntu: settings in XDG_CONFIG_HOME. FAILED on Windows: cold start. One recognised page over its limit and one PDF text job that crashed did not come back in the next run (9a65e70); the cause of the crash is not known.

**2026-12-31 Desktop UI, ribbon and templates on ARM64.** Implemented: PASS for Home, command palette, Office-style ribbon with customisation, modes, drawing, letters, transitions, animations, 33 templates and own templates. Working: PARTIAL, every ribbon tab, Home, Templates and the dark theme were opened in the real Mac window (37 of 37 checks); most commands were not clicked there. Verified: PARTIAL, by files the packaged engine saved (see `docs/progress.md`). Windows, Ubuntu, clean machine and independent review were NOT RUN.

**2026-12-31 PDF, OCR and Autosave additions on ARM64.** Implemented: PASS for deleting pages, pages to pictures, watermark, page numbers, notes, highlights, passwords, batches, print copy, Office to PDF for this Mac's own files, OCR turning, levelling, region, certainty, batches and searchable PDF, autosave interval, earlier versions, retention, temporary folder cleanup and the question before quitting. Working: NOT TESTED, because no one has used these in the running desktop window. Verified: PARTIAL, by generated files with the packaged workers and engine (see `docs/progress.md`). A real power cut, paper printing and real scans were NOT RUN.

**Offline storage and resources.** Mac source run with the desktop umask passed 194 tests plus 12 subtests. Twelve Windows-only checks skipped. Static UI validation, launch authentication and profile tests do not establish process-wide network isolation.

**Offline development previews.** [Hosted run 52725948130](https://github.com/NamanSharma123/innovative-office-ai/actions/runs/52725948130) at b76b451 passed Windows and Ubuntu native source navigation. Each packaged process reported 20 UI assets across four service checks. Service startup ranged from 45 to 113 ms on Windows, 33 to 49 ms on Ubuntu and 36 to 50 ms on the local installed Mac build. These times exclude UI and editor readiness. Two disposable profiles under one account exercised separate SQLite markers, preferences and synthetic recovery listings. Multi-account isolation and clean-machine acceptance remain open.

**Offline Desktop on ARM64.** 162 UI tests, 76 instrumented Cocoa editor checks and 29 offline tool checks passed. Dashboard filtering, selection menu, DOCX formatting, XLSX worksheets, recovery, translation restore and Locker round trip were exercised with synthetic data. The standalone launch sample averaged 206.43 MiB summed RSS and 1.09 percent CPU over the last ten samples for the app and newly observed WebKit processes. Helper attribution is approximate. This is an idle sample on one Mac, with no loaded editor in that instance. External documents, macros, full platform acceptance and commercial distribution remain open.

**2026-12-30 Local Suite on ARM64.** Passed 151 UI tests, 8 portable tests, 144 targeted security tests (1 Windows-only skip), 86 shared module tests (11 skips), 32 native worker/editor tests and 72 editor plus 27 offline Cocoa checks using synthetic fixtures. Checked DOCX formatting, worksheets, slide editing, OCR, translation, Locker round trip, PDF merge and recovery. Cocoa checks use instrumented windows with bundled resources. Main process launch and DMG copy startup verified separately. Python socket audit events cover the guarded operations only. Native network capture, full parity, independent security acceptance and clean-machine release tests are outstanding.

**2026-12-30 Platform preview.** Shared tests cover dashboard hiding, formatting focus, Hindi notices and jumping to page 61 of a simulated 100-page PDF. The three hosted OS jobs passed shared checks at cdad5c9. GTK remains development-only. Windows and Linux installed editing and isolation are unverified.

**2026-12-30 Offline Tools.** Implemented OCR text restoration, translation edit warnings, Locker form reset, full checkpoint feedback and pack validation. Working with synthetic documents in Cocoa. Verified five export contents, Locker round trip, interrupted replacement, process restart and same-Mac installation checks. Broader quality, security and distribution acceptance remain pending. [Commands and evidence](platform/macos-final-native.md#offline-tools-acceptance-on-apple-silicon).

**2026-12-30 Native window and dashboard.** Implemented Cocoa content minimum, visible-screen fit, drawer labels and active link focus. Working in WKWebView with synthetic input. Verified usable 520 × 560 minimum, 1220 × 700 resize, 15 labels, Home, End, arrow wrapping, pinning, collapse and expansion. Physical display changes and assistive technology remain open. [Tests and constraints](platform/macos-final-native.md#native-window-and-dashboard-navigation).

**2026-12-30 Mac worksheet tabs and formatting feedback.** Verified creation and switching with a synthetic two-sheet XLSX, Hindi cell feedback, row and column insertion, PDF output and reopening. Verified Writer Bold on and off, Arial and 22 pt. The native test harness uses injected file picks. Manual hardware input and arbitrary workbook compatibility remain open. [Scope](platform/macos-final-native.md#worksheet-tabs-and-selection-feedback).

**2026-12-30 Mac ribbon.** Implemented context-specific tabs, command icons, per-session AutoSave and a pinnable dashboard. Working in instrumented Cocoa for pinning, folding, switching tabs, zoom, editing, recovery and slide playback. Verified 143 frontend tests and 10 native checks. Complete Office feature and accessibility acceptance remain open. [Commands, scope and limits](platform/macos-final-native.md#ribbon-and-desktop-drawer).

**2026-12-30 Studio toolbar.** Implemented restricted toolbar commands and in-window slide show. Working in Cocoa for toolbar expansion, search entry, slide movement and presenting. Verified native file output for heading style, A5, replacements, alignment and slide order. Full parity remains open. [Evidence and limitations](platform/macos-final-native.md#studio-toolbar-on-apple-silicon).

**2026-12-30 Live Recovery.** Implemented encrypted autosaves and export receipt checks, protected validation and more formatting controls. Working in instrumented Cocoa for Writer autosave, close, restore and export. Verified synthetic three-format checkpoint round trips and targeted rejection cases. Full recovery acceptance, toolbar parity, general imports and macro execution remain open. [Commands and scope](platform/macos-final-native.md#live-recovery-on-apple-silicon).

**2026-12-30 Live Apple Silicon editors — PARTIAL.** Verified synthetic in-window editing and native Office round trips, including XLSX chart references, AutoFilter and PPTX Hindi content. Full toolbar parity, live recovery and external file security acceptance remain open. [Evidence and limits](platform/macos-final-native.md#live-editor-development-build-on-apple-silicon).

**2026-12-30 Apple Silicon draft editors.** Implemented and working in instrumented WKWebView. Verified the 20 synthetic steps for editing, rendering and tab state. Installed development bundle passed startup checks. Full interactive LibreOffice hosting and customer file acceptance remain open. [Scope](platform/macos-final-native.md#editor-workspace-on-30-december-2026).

See the [2026-12-29 ARM64 run](platform/macos-final-native.md) for updated macOS rows. Earlier matrix entries below are historical. Full acceptance remains open.

Audit date 2026-12-04, updated 2026-12-07/08 (see history), and 2026-12-18 for the macOS launcher slice on `feature/macos-native` (baseline `e4497fb`). Windows evidence remains from one Windows 11 development machine; macOS acceptance has not run. Update this file after every milestone.

## How to read it
Three independent statuses. None is inferred from another.
- **Implemented**: product code for the feature exists.
- **Working**: it was executed in the actual running desktop application (real window, real network check, nothing faked).
- **Verified**: automated and integration tests passed **and** the feature's acceptance criteria are met.

Values: `PASS`, `PARTIAL`, `FAIL`, `BLOCKED`, `NOT TESTED`. `FAIL` under Implemented means no code exists. `BLOCKED` means a security gate, approval or external resource prevents it. `PARTIAL` under Working includes features run in the real window only in the **development test mode** (`scripts/qa/pdf_dev_mode.py`, `ocr_dev_mode.py`: developer scripts that accept only files they generate). Such a feature is not usable in the product, and its row says so.

A phase is complete only when every mandatory feature in it is Verified `PASS`.

## Evidence keys
| Key | What it is |
|---|---|
| DA | Desktop audit 2026-12-04: `scripts/qa/desktop_audit.py`, results in `reports/audit-20261204/desktop-audit.json`. Source build, two launches, temporary data folder |
| FC | Full check `scripts/check.ps1`; the run for this audit is recorded in `progress.md` |
| NW | `tests/native/test_desktop_window.py`: real window and dialogs, **network protection faked**. Not evidence of Working in the product |
| PU | PDF audit 2026-12-05, development test mode, `reports/pdf-ui-20261205/` (21 checks passed, dialogs replaced by script) |
| OU | OCR audit 2026-12-05, development test mode, `reports/ocr-ui-20261205/` (20 checks passed, with accuracy figures) |
| OU2 | OCR audit after preprocessing, `reports/ocr-ui-20261205b/`; experiment `reports/ocr-experiments-20261205/` |
| DA2 | Desktop audit 2026-12-05 including Locker, `reports/audit-20261205-locker/` |
| DA3 | Desktop audit 2026-12-05 including licence and model import, `reports/audit-20261205-offline/` |
| PP | PDF audit 2026-12-07 in the normal window, nothing forced, file dialogs scripted: `reports/pdf-product-20261207/` |
| OP | Recognition audit 2026-12-07, same conditions: `reports/ocr-product-20261207/` |
| IA | INSTALLED program driven from outside with real Windows dialogs, 2026-12-07: `scripts/qa/installed_app_check.ps1`, `reports/installed-app-20261207/` (8 checks) |
| VA3 | Package verification 2026-12-07, `reports/verify-alpha-20261207.log` (24 checks) |
| DD | Documents audit 2026-12-07, development mode with opening and network gates forced, `reports/documents-ui-20261207b/` (14 checks). Not evidence of Working in the product |
| VA2 | Package verification 2026-12-05, `reports/verify-alpha-20261205e.log` (21 checks) |
| VA | `scripts/packaging/verify_alpha.py` 12/12 on 2026-12-04, build machine only |
| UI3 | Redesigned interface, 2026-12-07: desktop audit `reports/m3-desktop-audit/`, PDF 21 and recognition 20 checks in the normal window (`reports/m3-pdf-product.log`, `m3-ocr-product.log`), installed program 8 checks (`reports/installed-app-m3/`), package verification 24 checks (`reports/m3-verify-alpha.log`), 270 window pictures in `D:\InnovativeOfficeAI_Data\screenshots\after-20261207\` |
| PS | Protection setup, 2026-12-08, `reports/p0-setup-ui/`: panel in the normal window, desktop audit, package verification 30 checks, installed program 10 checks (PDF merge, recognition, translation, protection panel), full check `reports/checks/20261208T064112Z/` and frontend rerun |
| UP | Offline update, 2026-12-08: `scripts/qa/installed_update_check.py`, `reports/m6-update/` (9 checks), full check `reports/checks/20261208T081644Z/` |

## Summary (63 features, recounted 2026-12-22 by script from the rows below)

| Status | PASS | PARTIAL | FAIL | BLOCKED | NOT TESTED |
|---|---|---|---|---|---|
| Implemented | 45 | 13 | 5 | 0 | 0 |
| Working | 24 | 18 | 0 | 14 | 7 |
| Verified | 5 | 49 | 0 | 2 | 7 |

### Non-generative-AI scope (59 features)

The owner paused the AI Assistant and every contextual generative-AI feature. The four rows that are generative AI (AI panel inside the editors, Offline AI, Lite AI add-on and routing, Offline model packs) are excluded here so that they do not distort the current delivery scope; they stay in the tables below with their own statuses and are not deleted or hidden. The shared memory-admission row stays in scope because the scheduler serves PDF, OCR and translation as well.

| Status | PASS | PARTIAL | FAIL | BLOCKED | NOT TESTED |
|---|---|---|---|---|---|
| Implemented | 42 | 13 | 4 | 0 | 0 |
| Working | 24 | 16 | 0 | 13 | 6 |
| Verified | 5 | 46 | 0 | 2 | 6 |

| Phase section | Features | Working PASS | Verified PASS |
|---|---|---|---|
| Phase 1 | 19 | 10 | 4 |
| Phase 2 | 8 | 2 | 0 |
| Phase 3 | 6 | 4 | 1 |
| Phase 4 | 6 | 1 | 0 |
| Phase 5 | 3 | 1 | 0 |
| Phase 6 | 5 | 0 | 0 |
| Integrated editor | 16 | 5 | 0 |

No phase gate is passed: each still has mandatory features that are not Verified `PASS`.

## Next priorities
1. LibreOffice isolation acceptance (VM firewall run and installed-window editor tests), which keeps opening blocked in the product.
2. Writing assistant: run the installed-window test with enough free memory; a Hindi reader's review of it and of the translation.
3. Text recognition on real scans and photographs.
4. External: firewall run on a test VM, second-account test, clean-VM proof, genuine Office files, independent security review.

## Phase 1
| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| Desktop application: window, local service, authentication, clean exit | PASS | PASS | PARTIAL | DA, NW, `tests/security`, FC | Offline clean-VM proof NOT RUN. Second launch inside one process is not supported (the product never does it) |
| Dashboard: status, engine and restriction messages, planned tools labelled | PASS | PASS | PASS | UI3, DA (document tiles state the real restriction), `App.test.tsx`, `test_browser_dashboard.py` | - |
| Saved settings: theme and limits, kept after restart | PASS | PASS | PASS | DA, TEST-SET-01..03 | - |
| Storage management: usage, previewed cleanup | PASS | PASS | PARTIAL | DA, TEST-STO-13..15, `storage.test.tsx` | Quotas and refusing work on a full disk not implemented |
| Backup of application data | PASS | PASS | PARTIAL | DA, `test_storage.py`, `test_jobs.py` | Restore from the interface not exercised |
| Background jobs: progress, cancel, restart recovery | PASS | PASS | PASS | DA (backup job), `test_jobs.py`, `test_jobs_api.py`, `Jobs.test.tsx` | OS sandbox for workers not implemented (counted under isolation) |
| Recent files: list, remove, clear | PASS | PASS | PASS | DA, TEST-REC-10 | Reopening is counted under opening documents |
| Word processor: new document (DOCX) | PASS | BLOCKED | PARTIAL | DA (refused, reason shown), NW, `test_documents_api.py`, `test_document_editing.py` | Needs network protection verified; firewall rules not installed here; VM proof NOT RUN; visible editor check by a person NOT RUN |
| Spreadsheet: new document (XLSX) | PASS | BLOCKED | PARTIAL | DA, `test_document_editing.py`, `test_documents_api.py` | Same |
| Presentation: new document (PPTX) | PASS | BLOCKED | PARTIAL | DA, `test_document_editing.py`, `test_documents_api.py` | Same |
| New Word document from text | PASS | BLOCKED | PARTIAL | DA, `test_generate.py` | Same. Generation p50 10.8 s misses the 2 s target |
| Opening existing documents, Save As, save-back, conflicts, recovery | PASS | BLOCKED | PARTIAL | DA (no open control), `test_workcopy*.py`, `test_sprint_c.py`, `test_crash_recovery.py`; DD (development mode: open, save, Save As, conflict, restore after a crash) | Switched off in the product: LibreOffice isolation not verified; genuine Office files NOT RUN |
| Security: loopback boundary, tokens, redacted logs, safe paths | PASS | PASS | PARTIAL | NW, `tests/security`, FC | Threat model not approved by the owner; second-account test NOT RUN; open review items PK2, PK3, PK5, PK6; ZAP and Gitleaks NOT RUN |
| Security: hostile-document validation | PASS | BLOCKED | PARTIAL | `test_validator*.py` | Cannot be reached from the product while opening is off; Office-made hostile corpus NOT RUN |
| Security: network protection gate | PASS | PASS | PARTIAL | DA (real refusal), PS, `test_netguard.py` | Never run against installed rules; firewall install and capture NOT RUN; a linked video is still fetched (R-078) |
| Security: editor protection setup and repair | PASS | PARTIAL | PARTIAL | PS (check, diagnostics, consent step and cancel in the window; installed program shows the panel), `test_protection_setup.py`, `protection.test.tsx` | Install, repair and removal with administrator consent NOT RUN anywhere: test VM first |
| Security: file and process isolation (ADR 0005) | FAIL | BLOCKED | BLOCKED | `adr/0005-isolation-boundary.md` (experiment only) | For LibreOffice and macros. Product launcher not written; VM probes NOT RUN |
| Security: parser isolation for PDF and pictures (ADR 0006) | PASS | PASS | PARTIAL | TEST-ISO-01..11, PP, OP, IA, VA3 | One computer; UDP and listening sockets unverified; drives without access lists; independent review NOT DONE |
| Performance baseline against budgets | PARTIAL | NOT TESTED | PARTIAL | `benchmarks/baseline.md` | Some budgets missed; reference and 4 GB machines NOT RUN |

## Integrated editor (ADR 0009, added 2026-12-17)
Working is `PARTIAL` at most here: the runs were in the real window in development test mode. None of these has run in an installed product with verified network protection.

| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| New Writer document inside the application window | PASS | PASS | PARTIAL | `scripts/qa/installed_editors_check.ps1` on the installed build (Start-menu shortcut, real keyboard and dialogs, files checked on disk), 3 launch-close cycles 2026-12-21, 21 checks each, 0 FAIL; `reports/regression-editor-20261221.txt` (English and exact Hindi, bold, italic, DOCX, PDF) | Firewall isolation accepted only on the owner's laptop (no isolated lab: DNS, SMB, linked resources, McAfee untested); reopening a saved file is closed by the opening gate; images, Hindi IME, 150% scaling not tested |
| New Sheets document inside the application window | PASS | PASS | PARTIAL | same script and cycles (values, SUM and AVERAGE, XLSX formulas and cached results checked in the file) | Same limits; charts, sort, filter, CSV not exercised in the installed window |
| New Slides document inside the application window | PASS | PASS | PARTIAL | same script and cycles (text on two slides, new slide, duplicate, PPTX with 3 slides checked in the file) | Same limits; themes, layouts, Present mode, images not exercised in the installed window |
| Several documents open at once (tabs): Writer, Sheets, Slides, switch without saving, Save all, close question and Cancel, Close all | PASS | PASS | PARTIAL | `scripts/qa/installed_multidoc_check.ps1` run12 (exit 0, 21 PASS 0 FAIL; build 907c4e5 plus script-only commits; private evidence folder `evidence-multidoc-20261221`: three-tabs screenshots, metrics json); `tests/engine/test_embed_multidoc.py` (TEST-EMB-50..62), `editor.test.tsx` | One run that passed after several test-script defects were fixed (runs 1 to 11 failed on the test script or on low memory, see progress). Same-type multiples, 4 documents, crash recovery, autosave, behaviour under real memory pressure with normal applications NOT tested. Unsaved dots: seen in screenshots, not counted by automation. Switch time measured only as the UI-automation call (0.05 to 0.18 s), not paint time |
| New spreadsheet inside the application window | PASS | PARTIAL | PARTIAL | `scripts/qa/embedded_editor_dev_mode.py` (real window, real restricted LibreOffice, 34/34 on 2026-12-17; network gate and save dialogs replaced in that process): cells, `=SUM` calculated, Save, PDF | Formula Builder not inside the editor; CSV; toolbar chart/sort/filter buttons not individually asserted |
| New presentation inside the application window | PASS | PARTIAL | PARTIAL | `scripts/qa/embedded_editor_dev_mode.py` (real window, real restricted LibreOffice, 34/34 on 2026-12-17; network gate and save dialogs replaced in that process): new and duplicated slide, Save, PDF | Typing into slides, images, layouts, themes, running the show |
| Product Save, Save As, PDF, including shortcuts inside the editor | PASS | PARTIAL | PARTIAL | TEST-EMB-23, 24; `scripts/qa/embedded_editor_dev_mode.py` (real window, real restricted LibreOffice, 34/34 on 2026-12-17; network gate and save dialogs replaced in that process) | Every native menu item not clicked individually; read-only destination not run interactively |
| Editor control channel closed to other programs of the same user | PASS | PARTIAL | PARTIAL | TEST-EMB-22 (attack refused), TEST-EMB-25 (control: attack works without the lock) | Short window before the lock is applied; code injection by same-user malware not defended; independent review NOT RUN |
| Fast new document (prepared editor) | PASS | PARTIAL | PARTIAL | `scripts/qa/embedded_startup_timings.py`, 25+25 runs: warm p50 0.56 s, p95 0.60 s; cold p50 3.61 s; TEST-EMB-40..43 | Measured in the test host, not from a click in the installed product; 8 GB reference machine NOT RUN |
| Recovery of an unsaved untitled document (the editor's own copy when the application disappears) | PARTIAL | NOT TESTED | NOT TESTED | TEST-EMB-26: a recovery copy is written when the application disappears | Superseded for the user by the autosave row below; the old copy is not offered by the Recovery screen |
| Autosave and crash recovery of unsaved documents (several at once; Recovery screen, Recover and Remove, Home notice, settings) | PASS | PASS | PARTIAL | `tests/engine/test_autosave.py` (62 tests, store and manager with a fake editor; real validator), editor/recovery/storage vitest, contract tests; INSTALLED: `scripts/qa/installed_recovery_check.ps1` real keyboard, forced end of the application's own process tree, relaunch, Recover, Save As, file read from disk (English + Hindi): build 33cc300 6 of 6 runs PASS (14 checks each, `reports/recovery-s1..s6.txt`); on the earlier build da5fcd8 7 of 17 runs failed or were unusable: 3 harness mistakes (fixed) and 4 unexplained (see progress.md 2026-12-22 (4)) | Loss window = the autosave interval (default 5 minutes, 1 to 60, 0 = off); no content preview (nothing is parsed to make one); a snapshot of a document that came from a user file is restorable only when opening is enabled (gate closed); autosave covers Writer, Sheets and Slides only; no independent review; blank-editor flake on da5fcd8 not root-caused 2026-12-29 INSTALLED 807247f (`scripts/qa/installed_recovery_check.ps1`, `reports/recovery-r4.txt`, `-r6`, `-r7`): typed in a new Writer document, snapshot written (sealed), whole program tree ended with taskkill, relaunch, Recovery offered it, restored, saved under a name, file read from disk with another library: English, Hindi and second paragraph present. Tamper run (`recovery-t1`, `-t2`, `-t3`): a snapshot whose origin was changed is not offered. Independent review NOT DONE. |
| Home New Writer / Sheets / Slides tiles and banner open an untitled document inside the window (no Save As first, no separate editor window; a second New starts a second document) | PASS | PASS | PARTIAL | vitest (`documents.test.tsx`, `editor.test.tsx`); INSTALLED build 4739eef/2080208: `scripts/qa/installed_home_new_check.ps1` 1 run on 2080208, 8 checks PASS (`reports/home-new-h1.txt`): Writer, Sheets, second Writer = 3 tabs, no Save/Open dialog, 3 editor processes, no standalone LibreOffice window. One run only; readiness there was 13-15 s as seen through UI Automation with about 1 GB free RAM (the application's own `editor_ready` log is the measurement to use, see progress.md) |
| No blank editing area (reproduced on installed 164e35d in about 1 of 3 quiet multi-document runs; root cause found: the editor window was in place but BEHIND the application window because a move held back by the post limit was remembered as done) | PASS | PASS | PARTIAL | Fixed in 253d592 (`engine/embed/windows.py` `_step`; test TEST-EMB-74 fails without the fix, passes with it). Installed 253d592: 8 of 8 multi-document runs passed (d1-d8, 22 checks each, pixel check of the editing area after each editor is ready, no blank dump); the same check on 164e35d found blank areas in c1, b1, b2, q3. PARTIAL (not PASS) because the full regression on the final source is NOT RUN and only one machine / one memory state was tested. |
| Recovery trust model: snapshots sealed (HMAC-SHA256 under a Windows data-protection key), untrusted ones never offered or opened, restore checks the private copy against the seal (ADR 0013) | PASS | PASS | PARTIAL | TEST-REC-01..11 (`tests/engine/test_recovery_trust.py`, includes real DPAPI key test), installed kill/relaunch/recover and tamper runs (see autosave row). Not done: independent security review; other platforms have no key store yet, so recovery is closed there |
| Shared memory ledger, memory given back by idle documents, room made before a refusal (8 GB laptops) | PASS | PASS | PARTIAL | TEST-RES-01..07, TEST-TRIM-01..06. Installed 6dfb381 vs 807247f on this laptop, three documents open: editors 728 MB -> 294 MB in memory, application tree 1246 MB -> 806 MB, third document admitted with about 870 MB free; tab switch about 0.05-0.1 s in both (`reports/multidoc-g1.json`, `-j1.json`, `-k1.json`, `-k2.json`: 23/23 each). Not done: a matrix of free-memory levels, a second machine, 4 documents |
| Aurora Elite visual identity, batch 1 and the Home banner: Crystal White default, Aurora Midnight, System; local system fonts; tokens with checked contrast | PARTIAL | PARTIAL | PARTIAL | `src/lib/tokens.test.ts` (contrast of text, links, module colours, buttons and navigation on every surface, both themes; signature palette present), vitest; INSTALLED 4739eef: Home and Settings screenshots in all three themes (`reports/theme-shots-t2.txt`, screenshots private in `D:\InnovativeOfficeAI_Data\evidence-aurora`), the saved choice restored. NOT done: shell/tab/ribbon batches, other screens still use the old layout with the new colours, 100/125/150 % DPI not checked, native editor surface does not follow the theme |
| Document tabs | FAIL | NOT TESTED | NOT TESTED | - | One document at a time |
| AI panel inside the editors | FAIL | NOT TESTED | NOT TESTED | - | Assistant is a separate screen |

## Phase 2
| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| Templates: letter, report, invoice, quotation with preview | PASS | PASS | PARTIAL | DA (Hindi preview), `Templates.test.tsx` | Plain paragraphs only; no tables |
| Templates: save as Word document | PASS | BLOCKED | PARTIAL | DA (not offered), `test_generate.py` | Network protection |
| Word editing features: formatting, tables, headers, images, links, find and replace | PARTIAL | PARTIAL | PARTIAL | Provided by LibreOffice's window; real keyboard in the restricted window (`test_editor_interactive.py` TEST-VEIS-10 English/Hindi/bold, TEST-VEIS-13 table), saved and read back; synthetic files only | Images, headers, links, find and replace not exercised; genuine Word files NOT RUN; the product window is blocked while customer-file opening is off |
| Spreadsheet features: formulas, sort, filter, charts, CSV | PARTIAL | PARTIAL | PARTIAL | Real keyboard in the restricted window: cells and `=SUM` (VEIS-11), AutoFilter (VEIS-14), Data > Sort ordering 10/20/30 (VEIS-15) | Chart inserted and saved (VEIS-16); existing chart survives save (VEIS-18); CSV not exercised; Excel NOT RUN |
| Presentation features: slides, layouts, themes, presentation mode | PARTIAL | PARTIAL | PARTIAL | New slide with a typed title, save, reopen, PDF export in the restricted window (VEIS-12) | Layouts, themes, images, presentation mode not exercised; PowerPoint NOT RUN |
| ODT, ODS, ODP workflows | PARTIAL | BLOCKED | NOT TESTED | Validator accepts them; no new-document path | Create and save-as to ODF not offered |
| PDF tools: view, merge, split, extract, rotate, reorder, compress, images, text, metadata | PASS | PASS | PARTIAL | PP (every operation in the normal window with ordinary files, 21 checks), IA (installed program: merge), `test_pdf.py`, TEST-ISO-01..11, `pdf.test.tsx` Viewer added 2026-12-23: thumbnails, zoom, word search, saved results read in the same window; TEST-PDF-30..32, `pdf.test.tsx`; INSTALLED 2760844 (`scripts/qa/installed_modules_check.ps1`, real window and dialogs, outputs read by `scripts/qa/modules_verify.py`, 2026-12-23, `reports/modules-r5.txt`, 26 checks PASS + 10 independent checks PASS): thumbnails, zoom, search (3 hits), text extract, merge of two files (5 pages, order and text read back with PDFium). | Genuine third-party PDFs and a clean machine NOT RUN; independent review NOT DONE; parser container residuals in ADR 0006 Search finds text only (scanned pages need OCR); thumbnails for the first 40 pages; the other operations were not re-run in the installed window on this build (merge and text were). |
| Office to PDF conversion, previews, batch | PARTIAL | BLOCKED | PARTIAL | "Save as PDF" for a document in progress: `test_export_pdf.py` (real LibreOffice, restricted headless engine) | Batch and previews not implemented; files with charts are refused; real window NOT RUN; blocked while opening is off |

## Phase 3
| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| OCR: English printed text from PNG or JPEG | PASS | PASS | PARTIAL | OP (normal window; character errors clean 0.0%, degraded 2.7%), IA (installed program), `test_ocr_service.py`, TEST-ISO-* TEST-OCR-31 (chosen pages); INSTALLED 2760844 (`scripts/qa/installed_modules_check.ps1`, real window and dialogs, outputs read by `scripts/qa/modules_verify.py`, 2026-12-23, `reports/modules-r5.txt`, 26 checks PASS + 10 independent checks PASS): English picture read ("Installed check 4821"). | Generated pages only; real scans and photographs NOT TESTED; clean machine NOT RUN |
| OCR: Hindi | PASS | PASS | PARTIAL | OP (clean 3.4%, degraded 15.8%; mixed clean 1.4%, degraded 29.5%), VA3 (Hindi data loads in the packaged container) INSTALLED 2760844: Hindi picture read, similarity 0.88 to the source line, errors in conjuncts ("हनिदी" for "हिन्दी"). | Poor on small or blurred pictures; method chosen on the same kind of generated pages it is measured on; real scans NOT TESTED Still imperfect on conjuncts; synthetic font rendering only. |
| OCR to Word or Excel, PDF OCR | PASS | PASS | PARTIAL | OP (edit, copy, DOCX, XLSX, TXT, 2-page scan, progress, cancel), `test_ocr_service.py` INSTALLED 2760844: page selection "3, 1" read only those pages in that order; Word and text saved and read back. Export to Excel and opening the Word result inside the application were not run in this installed test. | Columns are aligned from word positions: one clean grid only, no table reconstruction claimed; clipboard write intercepted, not read back Opening the saved Word file in Writer waits for secure opening of existing files (gate). |
| Macros: detection, inventory, preservation | PASS | BLOCKED | PARTIAL | `test_validator_macros.py`, `test_macro_roundtrip.py`, `macros.test.tsx` | Needs opening; genuine VBA files NOT RUN |
| Macros: Security Center (policy display) | PASS | PASS | PASS | DA, `test_macro_policy.py`, `macros.test.tsx` | Shows that execution is off |
| Macros: editor, consent, trust settings, execution, compatibility | PARTIAL | BLOCKED | BLOCKED | `test_sprint_c.py`, `macros.test.tsx`; DD (Basic text editing in development mode); `test_macro_compat.py` records that an unprotected macro can write, read and use the network | Text editing of Basic modules in ODF copies only; execution, consent and trust settings not built; isolation boundary first |

## Phase 4
| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| Translation (Hindi and English, offline) | PASS | PASS | PARTIAL | `reports/translate-ui/` (normal window, both directions), `reports/installed-app-m5/` (installed program, English to Hindi), `reports/m5-verify-alpha.log` (both directions packaged), `test_translate.py`, `translate.test.tsx` Swap, clear, save as text or Word added; TEST-TRN-20; INSTALLED 2760844 (`scripts/qa/installed_modules_check.ps1`, real window and dialogs, outputs read by `scripts/qa/modules_verify.py`, 2026-12-23, `reports/modules-r5.txt`, 26 checks PASS + 10 independent checks PASS): English to Hindi, swap, Hindi to English, saved Word read back. | Optional add-on. Quality is weak (ADR 0007) and not judged by a Hindi reader; clean machine NOT RUN; Intel OpenMP licence not reviewed Quality limits unchanged (machine draft); one sentence per direction tested installed. |
| Offline AI: summarise, questions, writing, formula help (Qwen3.5-2B, optional add-on) | PASS | PARTIAL | PARTIAL | `reports/ai-eval-20261208/` (real model in the container: 11 tasks, speed, memory, stop), `reports/ai-verify-alpha.log` (installed add-on answers in the container), `test_assistant.py` (TEST-AI-01..15), `assistant.test.tsx`; installed window: `reports/ai-installed/assistant-refused-low-memory.png` | Installed window answer test NOT RUN: only about 745 MB was free, below the 800 MB floor, so the screen refused as designed. Formulas wrong in half the cases (4/8, 3/6). Hindi not judged by a reader. Classify not built. Model is loaded per answer. Not integrated into Writer/Sheets/Slides (they are blocked); links lead to the assistant. Add-on distribution blocked on legal review (ADR 0008) |
| Lite AI add-on (Qwen3.5-0.8B, reading tasks only) and automatic model routing | PASS | BLOCKED | PARTIAL | `test_assistant_router.py` (TEST-ROUTE-01..07), `test_assistant.py` (TEST-AI-16..18), `test_model_manifest.py` (TEST-MAN-01..04), `assistant.test.tsx`, `reports/lite-build-20261209.log` (pack built), `reports/lite-verify-alpha-20261209.log` (installed add-on checks), ADR 0008 addendum 3 | Real Lite inference in the container and in the installed window NOT RUN (about 1.1 GB free; the admission check declines, correctly); Lite peak inside the container not measured; no production signing key, so the manifest reports untrusted; library notices not collected, distribution blocked; procedure: `docs/testing/collaborator-ai-acceptance.md` |
| Visible editor isolation (restricted token, D3) | PASS | PARTIAL | PARTIAL | `test_editor_restricted.py` (TEST-VEIS-01..03), `test_created_document_isolated.py` (TEST-ISO-30), `test_editor_interactive.py` (TEST-VEIS-10..12, opt-in: real keyboard input), ADR 0005 addendum 2026-12-10 | Real window under the restricted token; created documents open in it on a private copy; real keyboard input saved and read back with independent libraries: Writer (English, Hindi, bold), Sheets (cells, formula), Slides (new slide with title), reopen of the working copy (stale lock removed), PDF export from the window into the working folder. No non-standard-format question in the product profile. Not done: tables/images/charts/sort/filter in the window, installed application, clean-VM network acceptance, genuine Office corpus. Gates `OPENING_USER_FILES_ENABLED`, `ISOLATION_BOUNDARY_VERIFIED` stay False
| Collaborator VM, firewall and offline acceptance package (D1) | PARTIAL | BLOCKED | NOT TESTED | `docs/testing/collaborator-vm-package.md`, `scripts/qa/vm/Test-VmReadiness.ps1` (run here: correctly NOT READY) | Needs a collaborator VM; nothing in the package has run on a VM |
| Offline model packs with verification | PASS | PARTIAL | PARTIAL | DA3 (import, list, remove with a test key and scripted dialog), `test_offline_import.py` | The product has no trusted key, so it refuses all packs; no inference engine |

## Phase 5
| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| Offline licensing | PASS | PARTIAL | PARTIAL | DA3 (refusal without a key; import with a test key), `test_offline_import.py`, `test_signed_and_locker.py`, `offline.test.tsx` | No production key; only model packs need a licence feature; see `docs/deployment/offline-licensing.md` |
| Encryption (Locker) | PASS | PASS | PARTIAL | DA2 (real window: lock, wrong password, unlock; dialogs scripted), `test_signed_and_locker.py` Vault added 2026-12-23 (create, lock and unlock, import, list, save a copy with SHA-256 check, verify, remove with confirmation, idle auto-lock, attempt throttling, encrypted index): TEST-VLT-01..07 (`tests/engine/test_vault.py`, 20 tests with `test_signed_and_locker.py`), `vault.test.tsx`; INSTALLED 2760844 (`scripts/qa/installed_modules_check.ps1`, real window and dialogs, outputs read by `scripts/qa/modules_verify.py`, 2026-12-23, `reports/modules-r5.txt`, 26 checks PASS + 10 independent checks PASS): create, add two files, lock, wrong password refused, close and relaunch, still locked, unlock, copies equal the originals by hash, storage holds no readable text or file names. | Independent cryptography review NOT DONE; one file at a time up to 200 MB; file name visible; no recovery of a forgotten password Independent cryptography review NOT DONE; password-only (no recovery); Python cannot erase a key from memory with certainty; opening a stored document inside the application is NOT offered (waits for the opening gate); auto-lock timing tested with a fake clock only, not waited out in the installed window. |
| Signed offline updates | PASS | PARTIAL | PARTIAL | UP (installed program: import, schedule, close, replaced, starts again), `test_offline_import.py`, TEST-UPD-01..07 | The product has no trusted key, so it refuses all updates; run with a throwaway key only; same version re-installed as "0.2.0"; unpacked files unprotected while waiting; clean machine NOT RUN. Mac (2027-01-02): preview, update and going back with two real builds in a disposable folder (`scripts/qa/macos_update_cycle.py`), `test_mac_update.py`; not run inside the packaged window |

## Phase 6
| Feature | Implemented | Working | Verified | Evidence | Remaining Issues |
|---|---|---|---|---|---|
| Windows installer | PARTIAL | PARTIAL | PARTIAL | VA3, IA | Unsigned internal alpha (verify 24/24, build machine only). Native licences of Tesseract libraries NOT verified: not distributable. Clean VM NOT RUN |
| OEM deployment (silent, preconfigured) | PARTIAL | PARTIAL | PARTIAL | VA3 (silent install, upgrade, log, default settings), `test_offline_import.py` | Build machine only; script installer, no MSI; no licence or key provisioning; clean VM NOT RUN |
| Linux | PARTIAL | PARTIAL | PARTIAL | - | Since 2027-01-01 an unsigned offline DEB kit was installed, upgraded and removed on a hosted Ubuntu runner; no physical machine, no signed package |
| macOS ARM64 | PARTIAL | PARTIAL | PARTIAL | ADR 0011 and [ARM64 verification](platform/macos-final-native.md#self-contained-development-build-on-apple-silicon) | Self-contained app startup and parser probes passed. Instrumented WebKit passed 28 steps including AVERAGE insertion. Synthetic worker tests covered DOCX, all six XLSX aggregates, PPTX, PDF, English and Hindi OCR and both translation directions. Full editor hosting, production isolation and clean-machine distribution remain open. |
| Memory admission for process jobs (PDF, OCR, translation, assistant) | PASS | NOT TESTED | PARTIAL | `tests/integration/test_jobs.py` TEST-JOB-20 (waits below the reserve, fails with `not_enough_memory`, thread jobs unaffected) | Caps are the job-object limits, not measurements of real peaks; real-workload multitasking on 8 GB and the 4/16 GB tiers NOT RUN


## Windows security branch, 2026-12-18 (not a phase table)

| Scope | Implemented | Working in installed product | Verified |
|---|---|---|---|
| Firewall policy checks and VM capture controls | Yes | NOT RUN | No, no lab capture |
| Embedded pipe ownership, listener checks and shutdown | Yes | NOT RUN | No, B19 residuals open |
| Nested URL and share reference rejection | Yes | NOT RUN | No, DNS and SMB isolation open |
| B22 saved formatting and negative dispatch checks | Test added | NOT RUN | No real engine |


## Follow-up Windows safeguards, 2026-12-18 (not a phase table)

| Scope | Implemented | Working in installed product | Verified |
|---|---|---|---|
| Pre-resume pipe check, endpoint monitoring, working-file and Save checks | Yes | NOT RUN | No, creation race and installed testing open |
| External commands, formulas and slide actions | Yes | NOT RUN | No, resolver and kernel traffic unverified |
| Media comparison and independent packet review | Developer tools | Not applicable | Synthetic inputs only |
| B22 Sheets and Slides saved output checks | Tests added | NOT RUN | No real engine |

## Windows final acceptance branch, 2026-12-29 (not a phase table)

| Scope | Implemented | Working in installed product | Verified |
|---|---|---|---|
| Window failure cause codes (.NET bridge, blocked files) | Yes | NOT RUN | No, host tests only (TEST-WIN) |
| Security gates G1-G8 and existing-file opening | Unchanged | NOT RUN | No, see `testing/windows-final-acceptance.md` |

## Mac accounts, security and installer (2026-12-31)

| Scope | Implemented | Working in the packaged Mac app | Verified |
|---|---|---|---|
| Data of each account kept apart | Yes | Checked with two home folders | Development tests only; second real account NOT RUN |
| Editor, worker and network isolation, closed script bridge | Yes | Yes | Development tests only; independent review NOT RUN |
| Application identity, component list, license texts | Yes | Yes | Development tests only; legal review NOT RUN |
| Install, upgrade and removal from the DMG | Yes | Yes, in a temporary folder | Clean Mac NOT RUN |
| Signing, notarization, stapling, Gatekeeper | No | No | No, needs an Apple Developer ID |
| Macros | Off by rule | Off | No |

## Mac files from elsewhere (2027-01-01)

| Scope | Implemented | Working in the packaged Mac app | Verified |
|---|---|---|---|
| Opening Office files from elsewhere | Behind the gate, off | Off | No, ADR 0003 gate is closed |
| Linked video stopped by the editor sandbox | Yes | Yes, in a test that bypasses the validator | Development test only |

## Ubuntu locker, window and packages; Windows worksheet (2027-01-02)

| Scope | Implemented | Working in the real window or package | Verified |
|---|---|---|---|
| Locker opened with the login keyring (Ubuntu) | Yes | Service with a real GNOME Keyring; not in the window | Development test only |
| Going back to an earlier package (Ubuntu) | Yes | Yes, in a bare container | Development test only |
| Icon and cache folder (Ubuntu) | Yes | NOT RUN | No |
| Worksheet area of Sheets (Windows) | Yes | No, drawn black | No, failed |
