# Requirement traceability — Phase 1
Refs: `docs/specs/INDEX.md`. Result: PASS, FAIL or NOT RUN. Owner "dev" = implementation (this repo); "owner" = Innovative AI Solutions (named person unassigned). A PASS covers only the stated platform and artifact. Later-phase requirements are added at their phase; absence here does not waive them.

| Req | Requirement | Ref | Task | Test ID | Result | Artifact | Owner |
|---|---|---|---|---|---|---|---|
| R-001 | Product specification preserved unchanged | C-MISSION | P1-03 | TEST-GOV-01 | PASS | tests/unit/test_governance.py | dev |
| R-002 | Mandatory stack; no Rust/Tauri/Electron | C-MISSION, V3-SCOPE | P1-03 | TEST-GOV-02 | PASS | tests/unit/test_governance.py | dev |
| R-003 | Supported Python and pinned, hashed dependencies | C-START, V2-AUDIT | P1-01 | TEST-DEP-01 | PASS | docs/dependencies/dependency-plan.md | dev |
| R-004 | Windows runtime compatibility of the core stack | C-START | P1-01 | TEST-DEP-02 | PASS | docs/adr/0001-desktop-architecture.md | dev |
| R-005 | Traceability matrix is well formed | V3-TEST | P1-03 | TEST-GOV-03 | PASS | tests/unit/test_traceability.py | dev |
| R-006 | PyInstaller compatibility of the core stack on Windows (probe only) | C-PERF, V3-DB | P1-14 | TEST-DEP-03 | PASS | docs/benchmarks/packaging-probe.md | dev |
| R-010 | Health and version endpoint under /api/v1 | C-ARCH | P1-04 | TEST-API-01 | PASS | tests/contract/test_api.py | dev |
| R-011 | JSON errors {code,message,request_id} | C-ARCH | P1-04 | TEST-API-02 | PASS | tests/contract/test_api.py | dev |
| R-012 | OpenAPI schema matches endpoints | C-ARCH, V3-TEST | P1-04 | TEST-API-03 | PASS | tests/contract/test_api.py | dev |
| R-013 | SR-01 authentication, deny by default | V2-SEC | P1-04 | TEST-SEC-01 | PASS | tests/security/test_loopback_boundary.py | dev |
| R-014 | SR-02 exact Host | V2-SEC | P1-04 | TEST-SEC-02 | PASS | tests/security/test_loopback_boundary.py | dev |
| R-015 | SR-03 exact Origin, no CORS, no cookies | V2-SEC | P1-04 | TEST-SEC-03 | PASS | tests/security/test_loopback_boundary.py | dev |
| R-016 | SR-05 CSP and security headers | V2-SEC | P1-04 | TEST-SEC-05 | PASS | tests/security/test_loopback_boundary.py | dev |
| R-017 | DEBUG off, loopback-only settings | V2-SEC | P1-04 | TEST-SEC-14 | PASS | tests/security/test_settings.py | dev |
| R-018 | SR-20 request size limits | V2-SEC, V3-DB | P1-04 | TEST-SEC-20 | PASS | tests/security/test_loopback_boundary.py | dev |
| R-020 | Request correlation, Server-Timing, safe metrics | V3-METRICS | P1-05 | TEST-OBS-01 | PASS | tests/security/test_observability_exposure.py | dev |
| R-021 | Redacted, rotating, bounded logs incl. disk-full | V3-DEBUG | P1-05 | TEST-OBS-02 | PASS | tests/security/test_log_redaction.py | dev |
| R-022 | No metrics listener beyond authenticated app APIs by default | V3-METRICS | P1-05 | TEST-OBS-03 | PASS | tests/security/test_observability_exposure.py | dev |
| R-023 | Instrumentation overhead measured against a baseline (in-process only) | V3-METRICS | P1-05 | TEST-OBS-04 | PASS | docs/benchmarks/baseline.md | dev |
| R-030 | SR-04 loopback ephemeral port, readiness, clean shutdown (Windows) | C-ARCH | P1-06 | TEST-LAUNCH-01 | PASS | tests/integration/test_launcher.py | dev |
| R-031 | Port cannot be taken over by another socket (Windows) | V2-SEC | P1-06 | TEST-LAUNCH-02 | PASS | tests/integration/test_launcher.py | dev |
| R-032 | Server-level body, header and connection limits | V2-SEC | P1-06 | TEST-LAUNCH-03 | PASS | tests/integration/test_launcher.py | dev |
| R-033 | Worker process trees die with the supervisor (Windows; no workers exist yet) | V3-DB | P1-06 | TEST-LAUNCH-08 | PASS | tests/integration/test_process_group.py | dev |
| R-040 | React dashboard: navigation, tool cards, unavailable and service error states (headless Edge, Windows) | C-UI | P1-07 | TEST-UI-01 | PASS | tests/e2e/test_browser_dashboard.py | dev |
| R-044 | Missing and unsupported engine states from real detection; no document actions offered | C-UI, C-PHASES | P1-10 | TEST-UI-05 | PASS | tests/engine/test_documents_api.py | dev |
| R-045 | Automated Tab/Enter, focus, overflow (3 widths) and text contrast (2 themes) checks | C-UI, V3-TEST | P1-07 | TEST-UI-06 | PASS | tests/e2e/test_browser_dashboard.py | dev |
| R-046 | Public UI shell: exact allow-list, no request-derived paths, no token (SR-05) | V2-SEC, C-ARCH | P1-07 | TEST-SEC-21 | PASS | tests/security/test_ui_serving.py | dev |
| R-041 | Client action timing with performance.now() (shown locally; office_ui_action_duration_seconds not fed) | V3-METRICS | P1-07 | TEST-UI-02 | PASS | tests/e2e/test_browser_dashboard.py | dev |
| R-042 | Bundled local assets only; page makes no non-loopback request (not a process-level capture) | V2-OFFLINE | P1-07 | TEST-UI-03 | PASS | tests/security/test_ui_serving.py | dev |
| R-043 | Keyboard, focus, screen reader and Hindi checks | V3-TEST | P1-07 | TEST-UI-04 | NOT RUN | | owner |
| R-050 | SR-06 navigation lock; no JavaScript bridge (real window, Windows) | V2-SEC | P1-08 | TEST-NAT-01 | PASS | tests/native/test_desktop_window.py | dev |
| R-052 | SR-24 token only added natively; absent from page, logs and data files (real window) | V2-SEC, C-ARCH | P1-08 | TEST-NAT-03 | PASS | tests/native/test_desktop_window.py | dev |
| R-053 | Traversal, junction, UNC/device names, Unicode/Hindi paths, picker API | V2-SEC | P1-08 | TEST-NAT-05 | PASS | tests/security/test_document_access.py | dev |
| R-054 | Real Windows file dialog: cancel and Hindi-path selection return no path | C-ARCH, V3-TEST | P1-08 | TEST-NAT-07 | PASS | tests/native/test_desktop_window.py | dev |
| R-055 | Product entry point opens and closes cleanly; fails closed without guards | C-ARCH, V2-SEC | P1-08 | TEST-NAT-10 | PASS | tests/native/test_desktop_window.py | dev |
| R-051 | SR-07 real file and folder symlink escapes refused (Windows, Developer Mode on) | V2-SEC | P1-08 | TEST-NAT-02 | PASS | tests/security/test_symlink_escapes.py | dev |
| R-060 | SQLite WAL, migrations, locks, indexes, backup, recent-file state (store only) | V3-DB | P1-09 | TEST-DB-01 | PASS | tests/integration/test_storage.py | dev |
| R-061 | Jobs: states, cancel, timeout, restart recovery, bounded workers (Windows processes) | C-ARCH, V3-DB | P1-09 | TEST-JOB-01 | PASS | tests/integration/test_jobs.py | dev |
| R-063 | Job API: 202, idempotency, 429 backpressure over real HTTP | C-ARCH, V3-DB | P1-09 | TEST-JOB-02 | PASS | tests/contract/test_jobs_api.py | dev |
| R-064 | SR-21 private folders with verified ACL (Windows) | V2-SEC | P1-09 | TEST-SEC-09 | PASS | tests/integration/test_storage.py | dev |
| R-062 | SR-09/10 document bounds and OS restriction of native parsing | V2-SEC | P1-10 | TEST-SEC-10 | NOT RUN | | dev |
| R-070 | Real creation and verified save of blank DOCX, XLSX, PPTX; new document opens in the native window; recent files listed | C-PHASES | P1-10 | TEST-ENG-01 | PASS | tests/engine/test_engine_real.py | dev |
| R-074 | Real desktop flow: button, Windows save dialog, engine, LibreOffice window, Hindi names | C-PHASES, V3-TEST | P1-10 | TEST-ENG-08 | PASS | tests/native/test_desktop_window.py | dev |
| R-075 | Cancel, timeout, malformed input and broken output; no headless engine orphans | C-DOD, V2-SEC | P1-10 | TEST-ENG-09 | PASS | tests/engine/test_engine_real.py | dev |
| R-076 | SR-08 on-load/on-close macros blocked and hardened settings effective (headless) | V2-SEC | P1-10 | TEST-SEC-23 | PASS | tests/engine/test_engine_real.py | dev |
| R-071 | SR-12 another standard Windows account cannot control the engine or reach application storage (procedure and probe ready; self-test only) | V2-SEC | P1-10 | TEST-SEC-08 | NOT RUN | | owner |
| R-072 | Originals untouched, atomic outputs | C-DOD, C-PHASES | P1-11 | TEST-ENG-02 | NOT RUN | | dev |
| R-073 | One real DOCX generation, opens in real editor | C-START | P1-11 | TEST-ENG-03 | NOT RUN | | dev |
| R-080 | Health benchmark, startup, RSS, overhead (>=200 requests, >=20 starts) | V3-BENCH, C-PERF | P1-12 | TEST-PERF-01 | NOT RUN | | dev |
| R-081 | Warm desktop startup p95 <=3 s (source build: measured 6.1 s) | C-PERF | P1-12 | TEST-PERF-02 | FAIL | docs/benchmarks/baseline.md | dev |
| R-065 | Review H1-H6, H9, H10 fixes; private-folder module coverage 93% (target 90%) | V2-SEC, V3-TEST | P1-09 | TEST-SEC-22 | PASS | tests/security/test_review_h_findings.py | dev |
| R-077 | SR-08 remote linked images not fetched: Writer DOCX/ODT/HTML in the visible editor and DOCX/ODT headless, with positive controls | V2-SEC, V2-OFFLINE | P1-10 | TEST-SEC-27 | PASS | tests/engine/test_editor_security.py | dev |
| R-078 | SR-08 external content in Calc and Impress not fetched, with positive controls. Result: XLSX/ODS/PPTX/ODP images, external workbook references, linked sheets and ranges, WEBSERVICE and linked objects: no request. **Linked video in PPTX and ODP: FETCHED (Windows Media Foundation)** | V2-SEC, V2-OFFLINE | P1-10 | TEST-SEC-34 | FAIL | tests/engine/test_external_content.py; reports/links-20261202/ (loopback server only, not a packet capture) | dev |
| R-086 | SR-08 Writer constructs beyond linked images: INCLUDEPICTURE, attached template (no working control: unproven), linked ODT section (visible: no request with control; headless: no control). altChunk, frames, OLE links, UNC untested | V2-SEC | P1-10 | TEST-SEC-33 | NOT RUN | tests/engine/test_external_content.py (5 skipped as NOT VERIFIED) | dev |
| R-087 | Packet capture of the external-content fixtures on an isolated VM, including DNS, UDP, SMB and other processes | V2-OFFLINE, V2-AUDIT | P1-14 | TEST-OFF-01 | NOT RUN | docs/testing/external-content-capture.md | owner |
| R-088 | Review L1: editor profile creation, launch and cleanup serialised; a launching profile is not deleted | V2-SEC | P1-10 | TEST-SEC-36 | PASS | tests/security/test_review_j_findings.py | dev |
| R-089 | SR-10 restricted native process for hostile files: low-integrity headless engine trial (evaluation only, not adopted) blocks writes outside, but not reads, network or same-user process kills, so the requirement is NOT MET | V2-SEC (SR-10) | P1-10 | TEST-SEC-37 | FAIL | docs/adr/0002-engine-isolation-evaluation.md; reports/low-integrity-20261202/ | owner |
| R-110 | SR-08 structural validator: bypass and regression tests (namespace-based attributes, content-type and relationship rules, forced format, ZIP layout, bounds, isolated worker), with accepted controls and real LibreOffice-written files | V2-SEC | P1-10 | TEST-VAL-33 | PASS | tests/engine/test_validator_hardening.py | dev |
| R-111 | Validator fuzzing and a legitimate Word/Excel/PowerPoint-made document corpus (false-rejection rate) | V2-SEC, V3-TEST | P1-10 | TEST-VAL-60 | NOT RUN | | dev |
| R-112 | SR-16 product-specific network enforcement (program firewall rules) proven by packet capture on an isolated VM, incl. linked video, DNS, SMB | V2-OFFLINE | P1-10 | TEST-NET-20 | NOT RUN | docs/testing/firewall-network-isolation.md | owner |
| R-113 | Network-protection check and fail-safe gate (synthetic rule data; real rules not installed anywhere) | V2-OFFLINE, V2-SEC | P1-10 | TEST-NET-04 | PASS | tests/engine/test_netguard.py | dev |
| R-114 | Review L2/M7: profiles holding recovery data are preserved with bounds (stand-in files; LibreOffice-written recovery data not reproducible in automation; no restore path) | V2-SEC | P1-10 | TEST-REC-06 | PASS | tests/security/test_crash_recovery.py | dev |
| R-115 | End-to-end crash recovery with LibreOffice-written recovery data and a user restore path | C-DOD | P1-10 | TEST-REC-20 | NOT RUN | | dev |
| R-116 | AppContainer isolation of LibreOffice (no network, no file access): blocked, LibreOffice cannot create its global pipes (re-diagnosed with controls) | V2-SEC (SR-10) | P1-10 | TEST-SEC-39 | FAIL | docs/adr/0002-engine-isolation-evaluation.md | owner |
| R-117 | Internal review 3 (validator, guard, installer, recovery): fixes re-reviewed | V2-AUDIT | P1-10 | TEST-AUD-04 | NOT RUN | security/threat-model/reviews/2026-12-02b-p1-10-internal-review-3.md | owner |
| R-118 | ADR 0003 private working copy: edit, restart, recover, explicit atomic save-back, conflict, Save As, discard, with the real LibreOffice and independent parsers (saved edits only) | V2-SEC, C-PHASES | P1-10 | TEST-WC-50 | PASS | tests/engine/test_workcopy_real.py | dev |
| R-119 | Working-copy logic: single-pass copy and hash, changes while copying, conflicts, locked original, bytes changed between check and write, backups, bounds, macro byte-identity guard | V2-SEC | P1-10 | TEST-WC-10 | PASS | tests/engine/test_workcopy.py | dev |
| R-120 | Verified network protection required before EVERY editor launch including blank creation; missing, disabled, corrupted and ineffective rule data fail safe | V2-OFFLINE, V2-SEC | P1-10 | TEST-NET-17 | PASS | tests/engine/test_documents_api.py | dev |
| R-121 | Macro-bearing formats recognised and inventoried (DOCM/XLSM/PPTM, ODF Basic, Python); legacy XLM, OLE, ActiveX refused; nothing else relaxed | ADD-001, V2-SEC | P1-10 | TEST-MAC-01 | PASS | tests/engine/test_validator_macros.py | dev |
| R-122 | Macros are not silently removed: ODF Basic parts byte-identical through a real LibreOffice save; genuine VBA project preservation NOT measured (no Office, LibreOffice cannot author one) | ADD-001 | P1-10 | TEST-MAC-20 | PASS | tests/engine/test_macro_roundtrip.py | dev |
| R-123 | Macros cannot read or write outside grants or cause network traffic: in the product there is NO boundary (measured: a macro writes and reads outside and reaches the network); a restricted-token engine blocked file effects only | ADD-001 s2.4 | P1-10 | TEST-MAC-41 | FAIL | tests/engine/test_macro_compat.py; docs/adr/0005-isolation-boundary.md | owner |
| R-124 | Macro execution cannot be enabled by any setting or code path; the policy states the real gate | ADD-001 s2 | P1-10 | TEST-MAC-50 | PASS | tests/engine/test_macro_policy.py | dev |
| R-125 | Validator false refusals and security failures measured on a 21-document corpus (2 known false refusals: charts with embedded data) with byte-mutation fuzz (720 runs, 0 exceptions) and hostile injection (371 runs, 0 accepted) | V2-SEC, V3-TEST | P1-10 | TEST-VAL-60 | PASS | tests/engine/test_validator_corpus.py | dev |
| R-126 | Genuine Microsoft Office-made DOCX/XLSX/PPTX/DOCM/XLSM/PPTM fixtures and VBA compatibility (no Office available) | C-DOD, ADD-001 | P1-10 | TEST-VAL-64 | NOT RUN | | owner |
| R-127 | Macro creation, recording, editing, Basic IDE, manual run, signed macros, trusted publishers, enterprise policy, controlled Python | ADD-001 | P1-10 | TEST-MAC-60 | NOT RUN | | owner |
| R-128 | Restricted-token brokered engine as the SR-10 boundary on a clean test VM (GUI dialogs, saving, printing, process spawn, COM, network with firewall) | V2-SEC (SR-10) | P1-10 | TEST-SEC-40 | NOT RUN | docs/adr/0005-isolation-boundary.md | owner |
| R-129 | Interface: documents in progress, recovery notice, save-back, conflict and discard confirmation, Macro Security Center and Macro Manager (component tests; real-window review NOT RUN) | C-UI | P1-10 | TEST-UI-10 | PASS | apps/frontend/src/components/sessions.test.tsx | dev |
| R-092 | Manual typing, formatting, saving, reopening, Hindi/Unicode, shutdown in Writer, Calc, Impress | C-DOD | P1-10 | TEST-MAN-01 | NOT RUN | docs/testing/manual-document-checklist.md | owner |
| R-091 | Secure opening of existing documents, gate G1-G8 (ADR 0003): validator, private copy, isolated check and network gate implemented; fuzzing, legitimate-Office fidelity corpus, isolation, network control and capture NOT done. Opening stays disabled | V2-SEC, C-PHASES | P1-10 | TEST-SEC-38 | NOT RUN | docs/adr/0003-secure-document-opening.md | dev |
| R-079 | On-open macros blocked in the visible editor, with positive control | V2-SEC | P1-10 | TEST-SEC-29 | PASS | tests/engine/test_editor_security.py | dev |
| R-082 | Opening existing and recent files is disabled at the service (TEMPORARY restriction; the C-PHASES open requirement is not met while disabled) | V2-SEC, C-PHASES | P1-10 | TEST-SEC-25 | PASS | tests/engine/test_documents_api.py | dev |
| R-083 | Create, edit via LibreOffice API in a visible window, save, reopen DOCX/XLSX(formulas)/PPTX with Hindi; independent parsing (typing by hand NOT covered) | C-PHASES, C-DOD | P1-10 | TEST-ENG-10 | PASS | tests/engine/test_document_editing.py | dev |
| R-084 | Review J1, J2, J4-J7, J9-J11 fixes | V2-SEC | P1-10 | TEST-SEC-31 | PASS | tests/security/test_review_j_findings.py | dev |
| R-085 | Tests cannot touch personal folders from Python; dialog harness confined to TEMP | V3-TEST | P1-10 | TEST-SEC-26 | PASS | tests/security/test_personal_folder_guard.py | dev |
| R-090 | SAST, SCA, native CVE, secret scan, SBOM, local API scan | V2-AUDIT, V3-TEST | P1-13 | TEST-SUP-01 | NOT RUN | | dev |
| R-100 | Offline clean-VM install and launch, zero external connections incl. children | V2-OFFLINE | P1-14 | TEST-OFF-01 | NOT RUN | | owner |
| R-101 | Threat model reviewed | V2-SEC, V2-AUDIT | P1-02 | TEST-AUD-01 | NOT RUN | security/threat-model/threat-model.md | owner |
| R-102 | Phase 1 gate audit | all | P1-15 | TEST-AUD-02 | NOT RUN | | owner |
| R-103 | Redistribution licenses and notices (incl. LibreOffice, WebView2 files, PyInstaller) | C-MISSION, V2-AUDIT | P1-14 | TEST-AUD-03 | NOT RUN | | owner |
| R-104 | Linux and both macOS architectures native results | C-MISSION, V3-TEST | P1-15 | TEST-NAT-09 | NOT RUN | | owner |
| R-105 | CI pipeline run on native runners | V3-TEST | P1-15 | TEST-CI-01 | NOT RUN | | owner |
| R-130 | DOCX generation from bounded user text: real engine, independent parse, atomic, never replaces, creation gate (editor view by a person NOT RUN) | C-START, C-DOD | P1-11 | TEST-GEN-01 | PASS | tests/engine/test_generate.py | dev |
| R-131 | Configured data folder is refused if relative, network, linked, synchronised, shared or without parent | V2-SEC | P1-13 | TEST-STO-01 | PASS | tests/security/test_storage_paths.py | dev |
| R-132 | Development cleanup previews first and removes only old leftovers inside its own private root | C-DOD | P1-13 | TEST-STO-06 | PASS | tests/security/test_storage_paths.py | dev |
| R-133 | Every API route refuses unauthenticated and foreign-host callers (in-process; not a DAST scan) | V2-AUDIT | P1-13 | TEST-SEC-60 | PASS | tests/security/test_route_sweep.py | dev |
| R-134 | Lab dashboard and alerts query only existing metrics (live scrape NOT RUN) | V3-METRICS | P1-12 | TEST-OBS-10 | PASS | tests/unit/test_observability_assets.py | dev |
| R-135 | Unsigned internal alpha: install, self-check, workers, tamper refusal, uninstall keeping data, on the build machine only | V2-OEM, C-PERF | P1-14 | TEST-PKG-01 | PASS | scripts/packaging/verify_alpha.py | dev |
| R-136 | No other account can rename, delete or re-permission a folder above a configured data folder (checked at startup) | V2-SEC | P1-13 | TEST-STO-10 | PASS | tests/security/test_storage_paths.py | dev |
| R-137 | A full check does not start without enough free disk space | C-DOD | P1-13 | TEST-STO-12 | PASS | tests/security/test_storage_paths.py | dev |
| R-138 | A headless load of a Hindi spreadsheet completes without crashing the engine (test harness) | V3-TEST | P1-10 | TEST-ENG-12 | PASS | tests/engine/test_workcopy_real.py | dev |
| R-139 | The alpha installer refuses a changed or unlisted file | V2-OEM | P1-14 | TEST-PKG-01 | PASS | scripts/packaging/verify_alpha.py | dev |
| R-140 | Server shutdown completes and releases the instance even if its wake-up socket fails | V3-DEBUG | P1-07 | TEST-LAUNCH-08 | PASS | tests/integration/test_launcher.py | dev |
| R-141 | Simultaneous network-protection checks share one query; an expired answer is never reused | V3-BENCH, V2-SEC | P1-12 | TEST-NET-20 | PASS | tests/engine/test_netguard.py | dev |
| R-142 | Settings are saved locally; damaged or unknown values become defaults | C-UI | P1-11 | TEST-SET-01 | PASS | tests/integration/test_maintenance.py | dev |
| R-143 | Storage cleanup removes only what its preview listed and never protected data | V2-SEC | P1-11 | TEST-STO-13 | PASS | tests/integration/test_maintenance.py | dev |
| R-144 | Settings and storage API is validated and sends no paths | V2-SEC | P1-11 | TEST-SET-03 | PASS | tests/contract/test_maintenance_api.py | dev |
| R-145 | Removing recent entries changes the list only; clearing all needs confirmation | C-UI | P1-11 | TEST-REC-10 | PASS | tests/contract/test_maintenance_api.py | dev |
| R-146 | OCR foundation: synthetic printed English read by real Tesseract in the limited worker (no UI; user images gated) | C-PHASES | P3 | TEST-OCR-01 | PASS | tests/engine/test_ocr.py | dev |
