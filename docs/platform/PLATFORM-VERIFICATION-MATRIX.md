# Platform verification matrix (2026-12-18)

See the [offline development record](../MASTER-PROGRESS.md) for the updated ARM64 app, Windows per-user setup, Ubuntu DEB, phase checklist and remaining release gates. Use synthetic documents only.

The [2026-12-29 Apple Silicon results](macos-final-native.md) supersede the historical ARM64 column below. The native application runs on one development Mac. No platform support declaration changes. The 2026-12-30 ARM64 development app passed installed startup with its own embedded engine on one Mac. See the [native checks and remaining gaps](macos-final-native.md#self-contained-development-build-on-apple-silicon). See [installed smoke gate and outstanding native checks](../testing/native-platform-acceptance.md). The Linux environment probe lacked WebKitGTK and could not create a bubblewrap network namespace; no Linux capability has been enabled.

Per capability and platform, three independent statuses (as in FEATURE-VERIFICATION-MATRIX.md): **I**mplemented (code exists
for that platform), **W**orking (run in the actual native application on that platform), **V**erified (tests plus acceptance
criteria passed natively). Values: PASS, PARTIAL, FAIL, BLOCKED, NOT IMPLEMENTED, NOT TESTED, NOT RUN. A platform is called
"supported" only when every mandatory row is V=PASS there. On December 18 no platform had met all gates. Evidence for Windows rows: `docs/progress.md` 2026-12-18 entries and the older matrix.

| Capability | Windows x64 (I / W / V) | macOS ARM64 | macOS Intel | Linux x64 |
|---|---|---|---|---|
| Local server, API, jobs, SQLite (`--check`) | PASS / PASS / PARTIAL | PASS / NOT TESTED / NOT RUN | PASS / NOT TESTED / NOT RUN | PASS / NOT TESTED / NOT RUN |
| Native desktop window | PASS / PASS / PARTIAL | PASS / PARTIAL (collaborator: one Apple Silicon Mac, ADR 0011) / NOT RUN here | NOT IMPLEMENTED / - / - | NOT IMPLEMENTED / - / - |
| Credential delivery (token not in JavaScript) | PASS / PASS / PARTIAL | PASS (native scheme relay) / PARTIAL / NOT RUN here | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Embedded editor host (Writer, Sheets, Slides in window) | PASS / BLOCKED (protection missing in the installed app; development mode 34/34) / NOT RUN | PARTIAL (LibreOfficeKit prototype: scripted DOCX edit/reopen, XLSX/PPTX preview; no interactive editing) / PARTIAL / NOT RUN | BLOCKED | BLOCKED |
| Editor process isolation | PASS / PARTIAL / PARTIAL | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Editor network isolation | PARTIAL (rules and scripts exist; DNS/SMB limits) / BLOCKED (0 rules) / NOT RUN (collaborator test pending) | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Parser sandbox for user PDF/pictures | PASS / PASS (installed merge, OCR 2026-12-18) / PARTIAL | PASS (sandbox-exec worker) / PARTIAL (synthetic PDF + English OCR) / NOT RUN here | NOT IMPLEMENTED | NOT IMPLEMENTED |
| PDF Studio, OCR, offline translation (shared code) | PASS / PASS (installed, 2026-12-18) / PARTIAL | PASS / NOT TESTED / NOT RUN | PASS / NOT TESTED / NOT RUN | PASS / NOT TESTED / NOT RUN |
| Private storage and permission checks | PASS / PASS / PARTIAL | PARTIAL (POSIX branch, untested) / NOT TESTED / NOT RUN | same | same |
| Secrets at rest | PASS / PASS / PARTIAL | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Engine detection and engine pack | PASS / PASS (installed engine detected 2026-12-18) / PARTIAL | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Signed offline updates (verification shared, applier per platform) | PARTIAL / NOT TESTED installed / PARTIAL | NOT IMPLEMENTED (applier) | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Native installer (contract P6) | PARTIAL (unsigned zip, Setup.ps1) / PARTIAL / PARTIAL | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Clean-machine offline proof | - / - / NOT RUN | - / - / NOT RUN | - / - / NOT RUN | - / - / NOT RUN |
| Hindi input and rendering, DPI/retina, multi-monitor | PASS / NOT TESTED / NOT RUN | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |

The capability table in code (`python -m ioai_launcher --platform-report`) must agree with the I column; test
`tests/unit/test_platform_support.py` fails if a non-Windows platform claims an isolation capability.
