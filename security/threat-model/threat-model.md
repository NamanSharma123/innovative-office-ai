# Threat model — Phase 1 (v0.1, 2026-11-26)
Status: author draft and self-review. **Owner review and independent review pending** (V2-AUDIT). This is not a VAPT.

## Scope and assets
Customer documents and their paths; per-launch session token; local database and logs; integrity of installed code, updates, model packs and entitlement; the user's OS account.

Attackers considered: a malicious document; a web page in the user's browser; another unprivileged local process or user; tampered installation or update media; a compromised dependency or build input.
Not defended: a compromised OS or administrator (V2-SEC). Malware already running as the same user can generally read process memory and user files; controls below do not claim to stop it.

## Trust boundaries and data flows
```
[other browsers / local processes] --TB2--> [Waitress+Django 127.0.0.1:ephemeral] <--TB1-- [pywebview UI]
[pywebview UI] --TB3 native bridge--> [launcher: file picker, token bootstrap]
[backend] --TB4 job IPC--> [worker processes] --parse--> [untrusted documents TB5]
[backend] --TB6--> [UNO bridge, LibreOffice Python] --named pipe TB7--> [soffice]
[backend] --> [SQLite, logs: user app-data TB8]
[signed media] --TB9--> [installer / updates / models / license]   [source+dependencies] --TB10--> [build and signing]
```
Document bytes stay on the machine. The API carries opaque document IDs, never client-chosen paths; paths enter only through the OS picker (or OS open-file events) handled by the launcher.

## Session design (decision)
The launcher creates a token of at least 256 bits per launch. The server runs in the launcher process, so the token is not passed by command line, environment, file or URL. The UI obtains it once through a bridge call and keeps it in memory; every API call sends `Authorization: Bearer`. No cookies are used, so cookie CSRF does not apply; if cookies are ever added, CSRF protection becomes mandatory. The server also enforces exact `Host` (`127.0.0.1:<port>`), exact `Origin` on unsafe methods (and on any request that sends one), no CORS headers, and a restrictive CSP. The static shell is the only unauthenticated content and holds no secret or user data.

## Threats and requirements
Status values: PLANNED, IMPLEMENTED (with passing test in traceability).

| Threat | Boundary | Abuse case | Requirement | Task | Status |
|---|---|---|---|---|---|
| T-01 | TB2 | Unauthenticated local client calls the API | SR-01 token on every API route, constant-time compare, deny by default | P1-04 | IMPLEMENTED (API boundary) |
| T-02 | TB2 | DNS rebinding reaches loopback | SR-02 exact Host including port | P1-04 | IMPLEMENTED |
| T-03 | TB2 | Web page sends cross-origin requests | SR-03 exact Origin, no CORS, bearer header only | P1-04 | IMPLEMENTED |
| T-04 | TB2 | Service reachable from LAN | SR-04 bind 127.0.0.1 only, ephemeral port | P1-06 | PLANNED |
| T-05 | TB1 | Script injection or remote content in UI | SR-05 CSP without inline/eval script, nosniff, no framing, local assets, escaped rendering | P1-04, P1-07 | PARTIAL: headers done; UI serving and webview behaviour P1-07/08 |
| T-06 | TB1/3 | Navigation to remote page that then uses the bridge | SR-06 block remote navigation and new windows; bridge only for the app origin; token bootstrap once | P1-08 | PLANNED |
| T-07 | TB3 | UI asks bridge or API for arbitrary files | SR-07 minimal bridge; picker grants; opaque IDs; canonical path, traversal/symlink/junction/UNC/device-name rejection; re-check at use | P1-08 | PLANNED |
| T-08 | TB5 | Macro, external link or embedded object executes or fetches | SR-08 macros off, no remote link updates, dedicated hardened engine profile | P1-10 | PLANNED |
| T-09 | TB5 | Zip bomb, huge page count, malformed file exhausts or crashes | SR-09 size/expansion/entry/time/memory bounds before and during parsing; parsing outside the UI process | P1-09, P1-10 | PLANNED |
| T-10 | TB4 | Parser or engine exploit gains user's rights | SR-10 restricted native processes (OS-specific design) with residual risk documented; process separation alone is not a sandbox | P1-09, P1-10 | PLANNED |
| T-11 | TB4/6 | Shell or argument injection through file names | SR-11 argument lists, no shell; validate names | P1-09, P1-10 | PLANNED |
| T-12 | TB7 | Local process connects to the UNO pipe and controls soffice | SR-12 random per-session pipe, shortest lifetime, no TCP listener; test other-user access; document same-user risk | P1-10 | PLANNED |
| T-13 | TB6 | Inherited PYTHON* variables or planted module hijack the bridge | SR-13 clear PYTHON*, `-s -P -B`, absolute verified interpreter path, install-directory script; not writable by standard users | P1-10 | PLANNED |
| T-14 | TB8 | Tokens, paths or document text leak into logs, metrics or errors | SR-14 redaction, bounded labels and logs, generic errors, DEBUG off | P1-04, P1-05 | IMPLEMENTED in backend (redacted logs); launcher wiring P1-06 |
| T-15 | TB8 | Disk full, corrupt or locked database, partial output overwrites original | SR-15 atomic outputs, originals untouched, WAL, bounded retry, safe failure | P1-09, P1-11 | PLANNED |
| T-16 | all | Product or child process (engine, WebView2) makes external connections | SR-16 disable engine/webview online features; capture DNS/TCP/UDP incl. children on clean VM; document OS-owned traffic | P1-10, P1-14 | PLANNED |
| T-17 | TB9 | Tampered installer, update, model or downgrade | SR-17 signatures and hashes verified before import, anti-downgrade, offline keys | P5, P6 | PLANNED |
| T-18 | TB10 | Malicious or vulnerable dependency, secret in repo | SR-18 hash-pinned locks, advisory and secret scans, SBOM, reviewed changes, no keys in source | P1-03, P1-13 | PLANNED |
| T-19 | TB8 | Orphan processes or temp files keep document data | SR-19 supervised process tree, cleanup on exit and crash recovery | P1-06, P1-09 | PLANNED |
| T-20 | TB2 | Request flooding or large bodies stall the UI | SR-20 body limits, bounded threads and queues, 429/503 | P1-04, P1-09 | PARTIAL: declared body length limit; server limits and backpressure P1-06/09 |

Later phases (add rows then): AI/RAG prompt injection (document text is data; no shell or file sending), model format and provenance, encrypted locker and recovery keys, offline entitlement, OEM golden-image identity.

## Known residual and open risks
- Same-user processes: can see the pipe name on the soffice command line and a UNO connection allows code execution as that user (T-12).
- No OS sandbox is designed yet (T-10). Windows candidates (restricted token, job object, AppContainer) need evaluation in P1-09; Linux and macOS separately.
- WebView2 and LibreOffice may attempt network access by themselves (T-16): unmeasured.
- pywebview bridge behaviour under the CSP is unverified (T-06).
- Dependency checks cover Python/npm advisories only, not native libraries.
