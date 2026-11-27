# Internal security review — P1-04 (commit 68668a3)
Date 2026-11-26. Reviewer: the project's read-only `security-reviewer` AI agent (user-approved). **Static reading only; nothing executed. Not independent VAPT, source-code audit or certification.**
The main session spot-checked the Waitress and Django facts behind F1, F2, F6 and F7 in the installed sources.

No Critical or High defects reported. Reviewer's view of current controls: exact Host and Origin, no CORS, constant-time bearer comparison, flag reset, DRF deny-by-default, fixed errors and DEBUG off held up; Waitress de-chunks bodies and drops underscore header names, so the length check also covers chunked bodies.

| ID | Severity | Kind | Finding | Required mitigation | Disposition |
|---|---|---|---|---|---|
| F1 | Medium | P1-06 requirement | Waitress buffers up to 1 GB to temp files before Django | Server body, header, connection, timeout and thread limits; socket tests | FIXED in P1-06 (TEST-LAUNCH-03) |
| F2 | Medium | P1-06 requirement (needs runtime test) | Waitress sets SO_REUSEADDR; on Windows the port may be hijacked and the token captured | Own socket with SO_EXCLUSIVEADDRUSE; hijack test | FIXED on Windows (TEST-LAUNCH-02; a control test reproduced the takeover without the fix). Linux/macOS unverified |
| F3 | Medium | P1-07/08 design gap | Bridge can hand the token to any loaded page; one-time delivery conflicts with reload | Origin check in bridge, navigation lock, defined reload behaviour | RESOLVED in P1-08 by design change: the token never enters JavaScript (see threat model v0.3). Not re-reviewed |
| F4 | Medium | Future static serving | Token required only under /api; a wrapper could bypass middleware | Deny by default with explicit public allow-list, served inside Django | FIXED for deny-by-default (TEST-SEC-01). Static allow-list rule applies in P1-07 |
| F5 | Low | Defect | Inherited DJANGO_SETTINGS_MODULE could enable DEBUG | Force product profile | FIXED: wsgi.py and launcher force the profile, DEBUG refused (TEST-SEC-14, TEST-LAUNCH-06/07). Packaging check P1-14 |
| F6 | Low | Defect | `Server` header; Waitress-level errors are plain text without our headers; middleware exceptions lacked headers | `ident=""`; headers on every app exit path; document server errors | FIXED: no Server/Via header, middleware paths keep headers (TEST-LAUNCH-04). RESIDUAL: Waitress protocol errors stay plain text |
| F7 | Low | Defect | No local logging; Django drops 500 diagnostics with DEBUG off | Redacted rotating logs | FIXED: launcher configures redacted logs (TEST-OBS-02, TEST-LAUNCH-05) |
| F8 | Medium | P1-09/10 requirement (needs runtime test) | UNO pipe visible to same user; killing soffice.exe may orphan soffice.bin; link updates not blocked | Job Object kill-on-close, UpdateDocMode and profile hardening, other-user pipe test | OPEN: P1-10 (T-12, T-19) |
| F9 | Medium | Design gap | Windows ignores tempfile modes; redirected TEMP could expose documents | App-owned folder with owner-only ACL, verified at startup | FIXED on Windows in P1-09 (TEST-SEC-09, icacls check). Not re-reviewed |
| F10 | Low | Test gaps | No real-socket tests for limits, duplicate headers, HEAD, server errors, encoded paths, bind; weak forged-header test; settings not pinned | Add tests | FIXED for settings, paths, socket limits, duplicate headers, HEAD, identity header and loopback bind. The weak forged-header assertion remains as a harmless extra |
| F11 | Info | Needs runtime test | CSP may block pywebview bridge, injected styles, workers | Verify in webview | Verified by developer tests in P1-07/08: app works under the CSP in the real window; pywebview bridge unused. Not re-reviewed |

## Residual risks
Same-user malware and administrators are out of scope; no OS sandbox exists; WebView2 and LibreOffice network behaviour is unmeasured.
## Not reviewed
Frontend, inventory scripts, manage.py, fixtures, generated schema, reports, packaging, Django internals beyond citations. Code added after 68668a3 (P1-05, P1-06) has **not** been reviewed by this agent.
