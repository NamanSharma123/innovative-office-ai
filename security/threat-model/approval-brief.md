# Threat model v0.6: approval brief
For the product owner. Full detail: `threat-model.md`. Prepared by the development assistant on 2026-11-27. **Not approved.** Reviews so far: author self-review and three static reviews by an internal AI agent (the latest covers P1-07 to P1-09). **No independent review, VAPT or certification.** The review fixes and all P1-10 code have not been reviewed.

## What is protected today (tested on one Windows 11 machine)
- Only the application window can use the local service. The login token is added by the desktop shell and never reaches page scripts.
- The window cannot leave the application, open pop-ups, or call into Python. No JavaScript bridge is used.
- Files are chosen in Windows dialogs. Network paths, links, special files and online-only files are refused. Existing files are never replaced.
- The database, temporary files, backups and logs are readable only by the current user and Windows itself.
- Background and engine processes have time, memory and process limits and are ended on cancel or exit.
- The automated engine only creates blank documents. Macros that run when a document opens or closes were blocked in engine tests.

## Residual risks and proposed handling
| # | Risk in plain words | Likely effect | Proposed mitigation | Proposal |
|---|---|---|---|---|
| 1 | **No sandbox.** A flaw in LibreOffice triggered by a file the user opens runs with the user's rights | Serious, needs a LibreOffice flaw | Keep the rule: nothing parses user files automatically. Ship LibreOffice security updates. Time-box more AppContainer work before conversion features | Accept for Phase 1 with the rule |
| 2 | **Remote links:** settings to block them are applied, but blocking was never observed | A document could reveal that it was opened, or fetch content | Network capture on a clean offline machine with hostile fixtures (P1-14), including the visible editor | Do not accept yet; P1-10 stays open |
| 3 | **Engine control channel:** another Windows user's access to the temporary UNO pipe is untested | If reachable, code could run as this user | Test with a second local account | Do not accept yet; P1-10 stays open |
| 4 | Macros in the visible editor are not tested, and a user can change its settings | A user could re-enable macros | Manual test with the hostile fixture; consider an administrator-locked setting at packaging | Test before release |
| 5 | The Windows file dialog can connect to an address the user types | Network access outside "offline" | Capture in P1-14; consider a stricter dialog; tell users | Accept pending P1-14 |
| 6 | A program on the same computer can stall the application by connecting slowly | Application freezes; no data exposed | Restart; revisit if the server is replaced | Accept |
| 7 | Programs already running as the same user can read files and memory | Outside what an application can stop | None | Accept as out of scope |
| 8 | A file could be swapped in the instant between the check and opening it | Opens a different file, needs a same-user attacker or shared folder | Open from a handle or private copy before any automatic parsing | Accept for editor opening only |
| 9 | The editor keeps running after the application closes | Intentional: protects unsaved work | Tell the user | Accept |
| 10 | Desktop shell depends on internal parts of pywebview 6.2.1; only the version is checked | An upgrade could silently weaken a guard | Pin; run the real-window tests on every upgrade; add file hashes at packaging | Accept with conditions |
| 11 | Developer options `--data-dir` and `--ui-dir` are still in the program | Someone controlling the launch command could load another interface | Remove from the packaged build (P1-14) | Must fix before release |
| 12 | LibreOffice and the webview may contact the internet by themselves | Breaks the offline promise | Clean-machine capture of all processes (P1-14) | Unverified; no offline claim until then |
| 13 | Linux and macOS: nothing here is verified | Unknown | Native testing before any support claim | No claim |

## Decisions needed
1. Scope: administrators, a compromised operating system and same-user malware are not defended against.
2. Token design: added natively, no bridge, relying on a pinned library (risk 10).
3. Risk 1: accept no sandbox with the "no automatic parsing of user files" rule, and choose an option in `docs/adr/0002-engine-isolation-evaluation.md` before conversion, preview or batch features.
4. Users may open their own, possibly untrusted, files in the native editor (risks 1, 4, 9). If not acceptable, "Open a file" must be disabled.
5. Accept risks 5 to 8 as listed.

## How to respond
Record your decision, name and role, date, the git commit reviewed and any conditions in the **Owner approval** table at the end of `threat-model.md`. The assistant will not fill it in. Approval is required for the Phase 1 gate; it does not close risks 2 and 3.
