# Threat model v0.7: approval brief
For the product owner. Full detail: `threat-model.md`. Prepared by the development assistant on 2026-12-01. **Not approved.** Reviews: author self-review and four static reviews by an internal AI agent. **No independent review, VAPT or certification.** Changes made after the fourth review have not been reviewed. Tested on one Windows 11 machine.

## Current state
- **Opening existing or recent files is turned off.** The application creates blank documents and opens only the one it has just made.
- Verified: linked images in text documents are not fetched (with controls that did fetch); on-open macros are blocked in the visible editor; other accounts get read-only access to LibreOffice's pipes according to their access lists; two editor-pipe attacks were reproduced and fixed.
- **No operating-system sandbox is implemented.**

## Residual risks
Severity is the development assistant's estimate. "Blocks Phase 1" means the Phase 1 gate; "Blocks sale" means commercial release.

| # | Risk | Severity | Affects | Proposed mitigation | Blocks Phase 1 | Blocks sale |
|---|---|---|---|---|---|---|
| 1 | No sandbox: a LibreOffice flaw runs with the user's rights | High if a flaw exists | Editor; any future parsing of outside files | Keep "no automatic parsing"; ship LibreOffice security updates; approve and test the low-integrity engine (partial) | No, with the rule and opening off | Yes: decide before opening or converting outside files |
| 2 | Another Windows account has not actually been tried against pipes and storage | Medium (unverified) | Shared computers | Run `docs/testing/cross-user-verification.md` | **Yes** (P1-10) | Yes |
| 3 | Spreadsheet and presentation external content: blocking unproven | Medium (unverified) | Sheets, Slides | Find a working control; clean-VM capture | **Yes** (P1-10 link requirement) | Yes |
| 4 | Existing files cannot be opened | Functional gap | Open and Recent | Turn on after risks 2, 3 and your decision on risk 1 | **Yes**: Phase 1 requires opening documents | Yes |
| 5 | Inside LibreOffice the user can open any local or web file | Medium | Editor | Explain to users; consider administrator-locked settings at packaging | No | Decide |
| 6 | Offline behaviour of LibreOffice and WebView2 never captured | Medium (unverified) | Offline promise | `docs/testing/offline-clean-vm.md` (P1-14) | **Yes** (offline proof) | Yes |
| 7 | Windows file dialog can connect to a typed address | Low | Save dialog | Capture in P1-14; consider a stricter dialog | No | Decide |
| 8 | A local program can stall the application or an engine job by connecting and waiting | Low (availability) | App, document creation | Accept | No | No |
| 9 | A file can be swapped in the instant before LibreOffice opens it | Low | Opening documents | Accept for the editor; private copy before any automatic parsing | No | No |
| 10 | Programs of the same user, and administrators, can read data | Out of scope | Everything | None possible in the application | No | State in documentation |
| 11 | Desktop shell relies on internals of pywebview 6.2.1 | Medium on upgrade | Window security | Pin; rerun real-window tests on any upgrade; file hashes at packaging | No | Yes, until hashes exist |
| 12 | Developer options `--data-dir`, `--ui-dir` still present | Low | Launch command | Remove from the package | No | **Yes** |
| 13 | LibreOffice is only checked by version and folder permissions, not signature; only 26.8.3 accepted | Low | Engine | Verify signature at packaging; test each new release | No | Decide |
| 14 | LibreOffice preferences reset each launch; "Document in use" appears after a crash | Usability | Editor | Accept, or design reviewed preference carry-over | No | Decide |
| 15 | Linux and macOS: nothing verified | Unknown | Those platforms | Native testing | No (Windows only) | Yes for those platforms |

## Decisions needed
1. Accept the scope exclusions (risk 10).
2. Accept the native token design and the pinned-library dependency (risk 11).
3. Risk 1: approve, reject or defer a **trial** of the low-integrity headless engine (ADR 0002). It protects writing only.
4. State the conditions for turning opening back on. Suggested: risks 2 and 3 closed, plus your written acceptance of risk 1 for files the user explicitly chooses, with a warning in the application.
5. Accept the editor trade-off (risk 14).
6. Accept risks 8 and 9.

## How to respond
Fill in the **Owner approval** table at the end of `threat-model.md` (decision, name and role, date, commit, conditions). The assistant will not fill it in. Approval does not close risks 2, 3 or 6.
