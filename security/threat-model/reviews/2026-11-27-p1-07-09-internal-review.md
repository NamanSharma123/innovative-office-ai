# Internal security review — P1-07, P1-08, P1-09 (commits e8ef1f9..bcbfbc0)
Date 2026-11-27. Reviewer: the project's read-only `security-reviewer` AI agent (user-approved). **Static reading only; nothing executed by the reviewer. Not independent VAPT, source-code audit or certification.**

No Critical, High or Medium findings; the reviewer found no token leak, no reachable JavaScript bridge and no injection path. G2–G4 confirmed fixed; G6 confirmed with two new issues (H2, H6).

| ID | Severity | Finding | Disposition (developer-verified, not re-reviewed) |
|---|---|---|---|
| H1 | Low | Private folders: owner and existing contents not checked | FIXED for db, tmp, backups, logs: owner and every child verified (TEST-SEC-09). The webview profile root is checked at root level only (WebView2 manages its contents) |
| H2 | Low | Cancelled chatty worker left its reader thread blocked | FIXED: queue drained after kill (TEST-JOB-01) |
| H3 | Low | Cloud placeholders and other reparse files accepted | FIXED: recall/offline attributes and non-cloud reparse files refused; real offline-attribute test, policy test for the rest. A real cloud provider is NOT RUN. Reparse folders other than links are not examined |
| H4 | Low | A URL typed into the file dialog returns a cached local copy; dialog folder came from `HOMEPATH` | PARTIAL: fixed starting folder; download-cache paths refused. The dialog itself can still connect (R-B) |
| H5 | Low | Library `on_webview_ready` ran outside the guard `try` | FIXED. Event ordering relies on WebView2 asynchronous dispatch; the native test observes our guards blocking navigation, not the very first event |
| H6 | Low | Blocking stdin write ignored cancel and deadline | FIXED: helper thread; real stuck-worker test |
| H7 | Low | Product entry point accepts `--ui-dir`, `--data-dir` | OPEN: remove from the packaged entry point (P1-14) |
| H8 | Info | Version check only; no hash of patched library and WebView2 DLLs | OPEN: hash manifest with packaging (P1-14). `tests/native` must pass on any upgrade |
| H9 | Info | Rules checked on the typed name only | FIXED: re-checked on the resolved name |
| H10 | Info | SDDL aliases could fail the check closed | FIXED: canonical SID spelling compared |

Info without ID: the developer harness writes the token to a temporary report that the tests delete (never packaged); the database backup cannot be cancelled during its single copy step; migration backups are not pruned.

## Reviewer's threat-model corrections
TM-1 to TM-6 applied in threat model v0.5.

## Not reviewed
`core/{permissions,errors,api_exceptions,views,performance_middleware,runtime}.py`, models and migrations, development and schema settings, frontend other than `api.ts`, packaging, most test files, the WebView2 SDK, Linux, macOS, and all changes made after the review (these fixes and P1-10). No runtime or network verification.
