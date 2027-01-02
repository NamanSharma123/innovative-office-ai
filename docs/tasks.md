# Tasks

See the [offline development record](MASTER-PROGRESS.md) for the updated ARM64 app, Windows per-user setup, Ubuntu DEB, phase checklist and remaining release gates. Use synthetic documents only.

**Offline storage and resources.** Verify native process and helper DNS, TCP and UDP traffic on disconnected and connected machines. Test offline installation on clean OS images with independent accounts before customer rollout.

**Offline development previews.** Test the packaged interactive UI offline on clean machines with separate OS logins. Check access denial between accounts, simultaneous sessions, upgrade and uninstall. Supply reviewed offline dependencies before distribution.

**Offline Desktop — partial.** Check IME, VoiceOver, multi-display focus and resizing, large files, crash and sleep cycles, full toolbar and worksheet management, real translation quality and clean-machine installation. Keep customer Office files and macros gated. Verify Windows and Linux separately.

**2026-12-30 Local Suite — PARTIAL.** Capture offline operation for the entire process tree on clean Windows, Linux and Mac hosts. Verify native worker isolation independently before enabling external Office files or macros. Mac Assistant still requires a vetted runtime, sandbox and protected history. Verify full editing parity and commercial packaging separately.

**2026-12-30 Cross-platform preview — PARTIAL.** Verify the GTK candidate in a real desktop session, Windows native editor focus during drawer changes, and installed packages on clean hosts. Keep untrusted documents and macros gated.

**2026-12-30 Offline Tools — PARTIAL.** Validate multi-file and noisy scan OCR, document translation and independent bilingual review, Locker security assessment, recovery under system power loss and upgrade with real Keychain profiles. Repeat installer acceptance on clean offline hardware before release signing. [Commands and evidence](platform/macos-final-native.md#offline-tools-acceptance-on-apple-silicon).

**2026-12-30 Desktop checks — PARTIAL.** Repeat with physical keyboard, VoiceOver, display changes, sleep and wake and clean-machine offline installation. Confirm native picker cancellation and unsaved work during system quit. [Scope](platform/macos-final-native.md#native-window-and-dashboard-navigation).

**2026-12-30 Mac worksheets — PARTIAL.** Verify rename, deletion, reordering and large workbooks before expanding worksheet management. Test mixed formatting, IME composition and switching with pending edits. Keep general formula entry, macros and untrusted imports gated. [Evidence](platform/macos-final-native.md#worksheet-tabs-and-selection-feedback).

**2026-12-30 Mac ribbon — PARTIAL.** Check mixed formatting from engine callbacks, keyboard and IME on real hardware, clipboard interoperability and responsive layouts at additional sizes. Preserve restricted external files and macro handling. [Commands, scope and limits](platform/macos-final-native.md#ribbon-and-desktop-drawer).

**2026-12-30 Studio toolbar — PARTIAL.** Compare secondary menu and icon commands, side panels, advanced document setup, presentation effects and physical print results. Keep security gates unchanged. [Evidence and limitations](platform/macos-final-native.md#studio-toolbar-on-apple-silicon).

**2026-12-30 Live Recovery — PARTIAL.** Test abrupt application termination, storage limits, upgrades, hardware input and every formatting action. Run shared security suites in a prepared checkout outside personal folders. Require independent opening and macro review. [Commands and scope](platform/macos-final-native.md#live-recovery-on-apple-silicon).

**2026-12-30 Live Apple Silicon editors — PARTIAL.** Next verify hardware input and IME, full filter and chart interactions, live recovery, multi-document scaling, resource use and isolation. Retain import and macro restrictions. [Evidence and limits](platform/macos-final-native.md#live-editor-development-build-on-apple-silicon).

**2026-12-30 cross-platform release hardening — PARTIAL.** Mac draft sheets now support restricted SUM,
AVERAGE, COUNT, COUNTA, MIN and MAX over earlier rows in the active column, with validated insertion from
Formula Builder. Installed-platform smoke gate added; see [native acceptance](testing/native-platform-acceptance.md).
Windows regression, full Mac acceptance and the Linux native shell and sandbox remain open. All user-document and macro security gates remain closed.

**2026-12-30 self-contained Mac packaging — IN PROGRESS.** ARM64 development build, ad-hoc signature verification, DMG verification, local installed smoke and targeted native tests passed. A clean machine and independent security review are still needed. See [macOS checklist](platform/macos-final-native.md). No release gate is closed.

**2026-12-30 editor workspace — PARTIAL.** Tested the native draft workflow and optional LibreOffice preview. Next verify the full input and selection path in a persistent isolated document host, then rich formatting, presentation controls and independent security acceptance. Keep untrusted documents and macro execution gated.

**macOS final native — IN PROGRESS, 2026-12-29.** Local ARM64 package and synthetic draft workflows exercised. Direct interactive hosting, independent isolation acceptance and distribution remain blocked. [Checklist](platform/macos-final-native.md).

Phase 1 started 2026-11-26 (user approval). Attended work only.
2026-11-26: P1-01 DONE (approvals A–D). PyInstaller probe needs approval E (before P1-14).

Status: TODO, IN PROGRESS, BLOCKED, DONE. Plan and sequencing: `product-completion-plan.md`. 2026-12-03: owner authorised independent P1-11..14 work while P1-10 external checks are open; no gate is waived. Contract refs: `docs/specs/INDEX.md`. Every task also meets C-DOD and updates security evidence.

| ID | Task | Depends | Refs | Done when (actually run) | Status |
|---|---|---|---|---|---|
| P1-01 | Read full contract; check dependency compatibility and licenses; list installs for approval; finalize ADR 0001; init git on a dev branch if approved | user go-ahead | C-START, C-ARCH, V2-AUDIT | ADR records evidence; user approved dependencies | DONE |
| P1-02 | Initial threat model, data flows, requirement traceability, test plan | P1-01 | V2-SEC, V2-AUDIT, V3-TEST | `security/threat-model/`, `docs/testing/test-plan.md`, `docs/inspection/traceability.md` reviewed | DONE (self-review only; owner review open: R-101, blocks P1-15) |
| P1-03 | Scaffold, pinned lockfiles, test/lint/type harness, setup instructions, license inventory | P1-02 | C-LAYOUT, V3-TEST | pytest, Vitest, Ruff, ESLint, tsc and frontend build run | DONE |
| P1-04 | DRF health/version, error schema, OpenAPI, per-launch auth, Host/Origin/CSRF, CSP, DEBUG off | P1-03 | C-ARCH, V2-SEC | API, contract and negative auth/rebinding tests | DONE |
| P1-05 | Request IDs, latency middleware, safe metrics, bounded redacted logs | P1-04 | V3-METRICS, V3-DEBUG | Redaction, label, rotation and disk-full tests | DONE |
| P1-06 | Waitress launcher on loopback, readiness, clean shutdown | P1-04 | C-ARCH | Smoke test: loopback only, no orphans | DONE |
| P1-07 | React dashboard, local assets, missing-engine/error states, client timing | P1-04, P1-05 | C-UI, V3-DB, V3-METRICS | Vitest, build, keyboard checks | DONE (real engine detection moved to P1-10: R-044; screen reader and Hindi checks NOT RUN: R-043) |
| P1-08 | pywebview window, minimal bridge, native file picker, opaque IDs, safe paths | P1-06, P1-07 | C-ARCH, V2-SEC | Native smoke; traversal/symlink/Unicode/Hindi path and navigation tests | DONE 2026-11-27 (Windows). 297 passed, 0 skipped, with Developer Mode enabled by the owner |
| P1-09 | SQLite WAL, job/recent-file state, bounded workers, timeout/cancel/recovery | P1-04 | C-ARCH, V3-DB | Migration, lock, cancellation, restart tests | DONE (Windows). OS sandbox not implemented: evaluated only, required before untrusted parsing |
| P1-10 | LibreOffice adapter: detect, missing state, create/open/save DOCX/XLSX/PPTX, recent files, macros off | P1-08, P1-09, LibreOffice installed | C-ARCH, C-PHASES, V2-SEC | Real-engine tests; saved files parsed independently; hostile/malformed cases; no orphans | IN PROGRESS (open; mandatory gates not met). Needs the owner: **approval to install firewall rules on a test VM (ADR 0004)**. Needs the owner's team: firewall/capture test (R-112), second-account test (R-071), manual checklist (R-092), clean-VM proof (P1-14). Open in code: **linked video in PPTX/ODP fetched despite the hardened profile (R-078 FAIL)** until network enforcement is installed and captured; opening existing/recent files **disabled** and not yet complete (R-082, R-091: validator fuzzing and Office-file corpus, isolation, network layer); crash-recovery restore path (R-115); fixes after reviews 3 and 4 not re-reviewed (R-117); review 4 open items NEW-5, NEW-9, L-1..L-7; macro execution stays disabled (ADDENDUM-001, no isolation boundary: R-123 FAIL, ADR 0005 needs the owner); VBA fixtures and GUI under restriction NOT RUN (R-126, R-128); last full check FAIL (1 timing-sensitive pytest case, see skip register). AppContainer blocked (R-116). Low-integrity trial not adopted (R-089) |
| P1-11 | One real DOCX generation operation, atomic output | P1-10 | C-START, C-DOD | Output parsed and opened in real editor | IMPLEMENTED, RELEASE BLOCKED (2026-12-03): text to DOCX with real-engine tests; refused in normal use until network protection is verified; visible editor check by a person NOT RUN |
| P1-12 | Health benchmark, startup/RSS measurements, observability overhead | P1-10 | V3-BENCH, C-PERF | `docs/benchmarks/baseline.md` with measurements or NOT RUN | IN PROGRESS: API, generation and firewall-query measurements; two targets MISSED; desktop startup and RSS tree not re-measured; no live Prometheus/Grafana |
| P1-13 | SAST, SCA, secret scan, SBOM, authenticated local API scan | P1-11 | V2-AUDIT, V3-TEST | Reports saved; unavailable tools NOT RUN | IN PROGRESS: SBOM (own script), Ruff security rules, secret pattern scan, route sweep, internal review. pip-audit PASS, Bandit 0 High, CycloneDX runtime SBOM; npm audit FAIL (dev-only cross-spawn, update needs approval); ZAP and Gitleaks NOT RUN |
| P1-14 | Offline clean-VM install/launch proof with network capture incl. child processes | P1-11, clean VM | V2-OFFLINE, V3-TEST | Evidence shows zero external runtime connections | IN PROGRESS: unsigned internal alpha built and installed/uninstalled on the build machine; clean-VM offline proof NOT RUN |
| P1-15 | Phase 1 gate audit (`/phase-gate`), README, release notes | P1-12–14 | all | Every gate PASS, FAIL or NOT RUN with evidence | TODO |

## Product completion directive, 2026-12-07
| ID | Task | Status |
|---|---|---|
| M1 | Sprint C: recovery restore, macro text editing, start-up profile, controlled document workflows | DONE as code and development-mode evidence (`b8966af`); product use blocked on LibreOffice isolation |
| M2 | Parser container for PDF and recognition; user files on | DONE on this computer, source and installed package (ADR 0006); independent review, clean machine NOT RUN |
| M3 | Premium interface redesign | DONE on this computer; owner review of the look, screen-reader and true 1920x1080 at 100% checks NOT RUN |
| M4 | LibreOffice and macro isolation | BLOCKED on the owner: AppContainer cannot run LibreOffice (ADR 0002); the restricted-token design (ADR 0005) needs firewall rules on a test VM, packet capture and approval. Linked media is already refused by the validator (TEST-VAL-04) |
| M5 | Offline translation and assistant trial | Translation DONE on this computer (ADR 0007); Hindi-reader review NOT RUN. Writing assistant built, packaged and measured (ADR 0008); installed-window answer test NOT RUN (low free memory); formulas unreliable |
| M6 | Licensing enforcement, update installation, recognition quality | IN PROGRESS: update installation DONE with a throwaway key (2026-12-08); entitlements need the owner; recognition on real scans TODO |
| M7 | Installer, OEM, platform preparation | TODO |
| M8 | Integration, performance, release acceptance | TODO |

| P0-NET | Editor protection: fix the check, setup and repair in product and installer | Code DONE and verified without elevation (2026-12-08); BLOCKED on the owner: run on a test VM (ADR 0005 D1) |

## Final integration directive, 2026-12-09
| ID | Task | Status |
|---|---|---|
| F1 | Visible editor isolation (D3) | DONE for start-up and the keyboard acceptance of Writer, Sheets and Slides (2026-12-10/11); installed application and VM network acceptance NOT RUN. Earlier note: PARTIAL: restricted visible launcher and working-copy-only gate built, folder boundary verified (TEST-VEIS-02/03); the restricted LibreOffice window does not start (blocker, ADR 0005 addendum); not wired into the product |
| F2 | Lite add-on (Qwen3.5-0.8B) and automatic routing | DONE as code and packaging (pack built, installs, integrity refusals verified, 108 interface/unit tests); real Lite inference in container/window NOT RUN (memory); notices and legal review open |
| F3 | Formula builder in the installed window; more functions; Sheets integration | DONE for the builder (installed window, 5 checks, 2026-12-11); the installed copy predates the 10-decimal display |
| F4 | Collaborator VM/firewall package (D1) | DONE as documents and a read-only readiness script; nothing run on a VM |
| F5 | Memory budget across LibreOffice, PDF, OCR, translation, jobs; hardware tiers from measurements | IN PROGRESS: admission for process jobs done (TEST-JOB-20); LibreOffice editor/preview admission, bounded caches, idle shutdown, measured tiers TODO |
| F6 | Writer/Sheets/Slides enablement, Macro Manager, AI in editors | IN PROGRESS: keyboard acceptance of tables, filter, sort, charts; charts no longer lost on save (B16); Save as PDF for documents in progress; images, Save As/conflict/recovery in the window, AI in editors TODO; opening stays off until D1 passes |
| F7 | Licensing/updates/installer finishing, third-party notices, Linux/macOS preparation, premium UI screenshots | TODO |
| F8 | Full regression (`scripts/check.ps1`) at an integration checkpoint | DONE at 0eb3411's content (2026-12-11); rerun at 8a0f3e5 (2026-12-14), see progress.md |

## Final product completion directive, 2026-12-17
- [x] B20: Save, Save As, Ctrl+S, Ctrl+Shift+S, PDF and Close of the embedded editor go through the application (dev-mode in-window acceptance 34/34)
- [x] B19: no UNO endpoint; LibreOffice instance pipe locked; attack and control tests (residuals open, owner decision pending)
- [x] B21: prepared spare editor, measured over 25 cold and 25 warm starts
- [x] Sheets and Slides edited inside the application window (new document, edit, save, PDF, close)
- [ ] Package from the current commit, verify, fresh non-privileged install check
- [ ] Recovery copy of an untitled document offered in the UI; autosave timer
- [ ] Document tabs; close-application confirmation with an open modified document
- [ ] Writer images/styles/reopen; Sheets CSV and Formula Builder in the workflow; Slides themes
- [ ] AI panel inside the editors, with confirmation before applying
- [ ] Display acceptance: 100% and 150% DPI, multi-monitor, real Hindi IME
- [ ] External: VM network acceptance, independent security review of B19


### Windows acceptance branch, 2026-12-18
- [x] Strengthen pipe ownership, launch checks, document reference validation and VM evidence collection.
- [ ] Rebuild matching packages, confirm guest administrator authorization and isolated dual-stack lab.
- [ ] Complete firewall, DNS/SMB, filesystem, B19 and B22 acceptance before installed editor workflows.


### Windows integration checks
- [x] Add live endpoint monitoring, pre-resume checks, safer publication and offline evidence tools.
- [ ] Compare with the latest development baseline and review overlapping edits before integration.
- [ ] Verify wrappers and archive hashes against trusted build metadata. Keep B19, DNS and SMB open.

See the [Windows editor acceptance procedure](testing/windows-editor-acceptance.md) for this branch.
## macOS native development directive, 2026-12-18
| ID | Task | Status |
|---|---|---|
| MAC-01 | Native Cocoa/WebKit launcher, authenticated UI/API resource bridge, per-user paths | PARTIAL. Native WebKit window and six shell tests passed. Single-use authentication remains open. |
| MAC-02 | App Sandbox, helper process/network/filesystem/UNO isolation | PARTIAL. Private parser sandbox and device probes tested. Production helper and editor isolation remain open. |
| MAC-03 | PDF, OCR, translation, locker, formula builder, templates, recent/recovery/settings acceptance | PARTIAL. Synthetic PDF merge, preview, reopen and English OCR passed in compiled workers. Translation pack absent. |
| MAC-04 | ARM64 LibreOffice/UNO editor feasibility | PARTIAL. LibreOfficeKit ARM64 scripted Writer edit and three rendered formats. Interactive host remains open. |
| MAC-05 | `.app`, offline installation, ARM64 licenses, signing/notarization, Intel assessment | PARTIAL. Local ad-hoc Apple Silicon development app and ZIP. Distribution and Intel remain unverified. |

## Windows final acceptance, 2026-12-29
- [ ] Lab: disposable Windows 11 x64 VM, two accounts, isolated network with canary, capture, independent reviewer.
- [ ] Run G1-G8 and the document and packaging workflows (`testing/windows-final-acceptance.md`).
