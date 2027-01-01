# Threat model — Phase 1 (v0.10, 2026-12-02)
Status: **AWAITING OWNER APPROVAL** (see the approval section at the end). Author draft plus seven static reviews by an internal AI agent (`reviews/`; the latest is `reviews/2026-12-02c-p1-10-internal-review-4.md`: no Critical; two High (macro-mode validator gaps NEW-1, NEW-2) fixed with tests, **the new fixes are not re-reviewed**; NEW-5, NEW-9 and Low items open). **Independent review pending** (V2-AUDIT). This is not a VAPT.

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
The launcher creates a token of at least 256 bits per launch. The server runs in the launcher process, so the token is not passed by command line, environment, file or URL. **The token never enters JavaScript** (changed in v0.3; v0.2 had the UI fetch it through a bridge call). Inside WebView2 the native layer sets `Authorization: Bearer` on a request only if it is a fetch/XHR, to the exact app origin under `/api/v1/`, made while the window shows the application document; any hook error leaves the request without a credential. No cookies are used, so cookie CSRF does not apply; if cookies are ever added, CSRF protection becomes mandatory. The server also enforces exact `Host` (`127.0.0.1:<port>`), exact `Origin` on unsafe methods (and on any request that sends one), no CORS headers, and a restrictive CSP. Reload works because the credential stays native. Script running in the application origin could still call the API (CSP and local-only assets limit that), but it cannot read or export the token.

**No JavaScript bridge.** pywebview 6.2.1's bridge resolves any dotted attribute name posted by a page, returns Python tracebacks to it and uses `new Function` (source reading). Web messages and host objects are disabled and its message and new-window handlers are replaced. pywebview still injects its `window.pywebview` script after each navigation; it has no channel to Python and exposes no native function (TM-1). Native actions are authenticated API calls (the file picker takes no input). These hooks depend on library internals: the version is pinned and checked, and a window whose guards did not install is closed.

The static shell is the only unauthenticated content and holds no secret or user data. It is read into memory at startup from a launcher-chosen folder; only GET/HEAD on those exact paths skip the bearer check (Host, method, Origin and size checks still apply). Any local process can therefore read the shell. UI serving, the desktop window and the job service had a third static review by the internal agent (`reviews/2026-11-27-p1-07-09-internal-review.md`). Its fixes were not re-reviewed, and **no independent review has been done**.

## Threats and requirements
Status values: PLANNED, IMPLEMENTED (with passing test in traceability).

| Threat | Boundary | Abuse case | Requirement | Task | Status |
|---|---|---|---|---|---|
| T-01 | TB2 | Unauthenticated local client calls the API | SR-01 token on every API route, constant-time compare, deny by default | P1-04 | IMPLEMENTED (API boundary) |
| T-02 | TB2 | DNS rebinding reaches loopback | SR-02 exact Host including port | P1-04 | IMPLEMENTED |
| T-03 | TB2 | Web page sends cross-origin requests | SR-03 exact Origin, no CORS, bearer header only | P1-04 | IMPLEMENTED |
| T-04 | TB2 | Service reachable from LAN | SR-04 bind 127.0.0.1 only, ephemeral port | P1-06 | IMPLEMENTED (Windows) |
| T-05 | TB1 | Script injection or remote content in UI | SR-05 CSP without inline/eval script, nosniff, no framing, local assets, escaped rendering | P1-04, P1-07 | IMPLEMENTED (Windows): headers, in-memory exact-path UI serving; CSP verified in headless Edge, app verified in the real window |
| T-06 | TB1/3 | Navigation to remote page that then uses the bridge | SR-06 only the app document may be navigated to; block frames, new windows, permissions, external schemes, downloads; no bridge | P1-08 | IMPLEMENTED (Windows). Navigation and new-window blocks observed in the real window; frame, permission and download blocks not exercised |
| T-07 | TB3 | UI asks bridge or API for arbitrary files | SR-07 picker grants; opaque IDs; canonical path, traversal/symlink/junction/UNC/device-name/network-drive/online-only-file rejection; re-check at use (substituted drives over network drives, DFS and real cloud providers untested) | P1-08 | IMPLEMENTED (Windows), real symlink escape tests pass. A check-to-open race remains: parsers must open once (P1-10) |
| T-08 | TB5 | Macro, external link or embedded object executes or fetches | SR-08 macros off, no remote link updates, dedicated hardened engine profile, structural validation before opening | P1-10 | PARTIAL. **Profile:** with the shipped profile, requests to a loopback server were not seen for linked images, external workbook references, linked sheets and ranges, WEBSERVICE, linked objects (XLSX, ODS, PPTX, ODP), linked images in DOCX, ODT, HTML and linked ODT sections, each with a permissive control that fetched. **FAIL: a linked video in PPTX/ODP IS fetched** (R-J). **Not demonstrable (no control possible):** six Writer constructs that LibreOffice 26.8.3 does not act on even when permissive (INCLUDEPICTURE, INCLUDETEXT, VML link, altChunk, frame, attached template). **Validator (layers 1-4):** structural, default-deny, parser-based, run in a limited worker: refuses all 20 external-content fixtures, macros, embedded objects, encryption, DTDs, bombs; tested with bypass attempts and real LibreOffice-written files; fuzzing and a legitimate-Office corpus NOT RUN. On-open macros blocked in the visible editor and on-open and on-close headless. A user can change settings inside the editor. The scripting API bypasses macro security, so product code never invokes document scripts. Opening user files is disabled |
| T-09 | TB5 | Zip bomb, huge page count, malformed file exhausts or crashes | SR-09 size/expansion/entry/time/memory bounds before and during parsing; parsing outside the UI process | P1-09, P1-10 | PARTIAL: the validator bounds file size, entries, expansion (streamed, not trusted from headers), ratio, XML depth and part size, and runs in a separate process with a memory limit and a 60 s hard limit (a timeout is a refusal); job processes have time, memory, process-count and protocol-size limits (Windows). Page-count and LibreOffice-side limits are not set |
| T-10 | TB4 | Parser or engine exploit gains user's rights | SR-10 restricted native processes (OS-specific design) with residual risk documented; process separation alone is not a sandbox | P1-09, P1-10 | **OPEN**: resource limits only. AppContainer is **blocked** for LibreOffice 26.8.3 (it cannot create its global pipes; ADR 0002). The low-integrity engine is evaluated, **not adopted** (blocks writes only) |
| T-11 | TB4/6 | Shell or argument injection through file names | SR-11 argument lists, no shell; validate names | P1-09, P1-10 | IMPLEMENTED (Windows): argument lists only for workers, engine and editor; document paths validated and absolute |
| T-12 | TB7 | Local process connects to the UNO pipe and controls soffice | SR-12 random per-session pipe, shortest lifetime, no TCP listener; test other-user access; document same-user risk | P1-10 | PARTIAL: measured access list on the UNO and instance pipes: write only for the owner, SYSTEM, Administrators; Everyone and Anonymous read. Pipe names are listable, so randomness is not secrecy. The editor uses a new profile and pipe per launch (J1, J2). **Test with a second account NOT RUN**; remote SMB access untested |
| T-13 | TB6 | Inherited PYTHON* variables or planted module hijack the bridge | SR-13 clear PYTHON*, `-s -P -B`, absolute verified interpreter path, install-directory script; not writable by standard users | P1-10 | PARTIAL: clean environment, `-s -P -B`; engine found through machine registry keys only, tested release 26.8.3 only, and refused unless its folder, main programs and parents cannot be changed by ordinary users. Binaries are not signature-verified; the application's own folder is a packaging check (P1-14) |
| T-14 | TB8 | Tokens, paths or document text leak into logs, metrics or errors | SR-14 redaction, bounded labels and logs, generic errors, DEBUG off, no unconfigured stderr fallback, value-free aggregated rejection events | P1-04, P1-05 | IMPLEMENTED (errors and logs; review G2, G3 fixed) |
| T-15 | TB8 | Disk full, corrupt or locked database, partial output overwrites original | SR-15 atomic outputs, originals untouched, WAL, bounded retry, safe failure | P1-09, P1-11 | PARTIAL: atomic helper, WAL, lock retry, damaged/newer database refused untouched. Real disk-full and document outputs P1-11 |
| T-16 | all | Product or child process (engine, WebView2) makes external connections | SR-16 disable engine/webview online features; **enforce** that LibreOffice cannot connect; capture DNS/TCP/UDP incl. children on clean VM; document OS-owned traffic | P1-10, P1-14 | PARTIAL. Owner decision 2026-12-02: external runtime traffic is not an acceptable limitation. Enforcement design: program-specific firewall block rules for all 29 LibreOffice programs (ADR 0004), installer prepared and **NOT installed anywhere**. Implemented: read-only verification of the effective policy and a fail-safe gate (opening user files requires `protected`). **No capture exists; no claim of zero external traffic.** Known gaps: SMB, DNS service lookups, loopback, WPAD |
| T-17 | TB9 | Tampered installer, update, model or downgrade | SR-17 signatures and hashes verified before import, anti-downgrade, offline keys | P5, P6 | PLANNED |
| T-18 | TB10 | Malicious or vulnerable dependency, secret in repo | SR-18 hash-pinned locks, advisory and secret scans, SBOM, reviewed changes, no keys in source | P1-03, P1-13 | PLANNED |
| T-19 | TB8 | Orphan processes or temp files keep document data | SR-19 supervised process tree, cleanup on exit and crash recovery | P1-06, P1-09 | PARTIAL: every process that stays in the job object ends on cancel, timeout, shutdown and supervisor death (processes started through WMI, Task Scheduler or out-of-process COM would escape it); work folders removed at once or at next start (Windows). Engine processes P1-10 |
| T-20 | TB2 | Request flooding or large bodies stall the UI | SR-20 body, header, thread and connection limits; job backpressure with 429/503 | P1-04, P1-09 | PARTIAL: server and application limits tested; job queue capped at 32 with 429 and Retry-After. Excess connections wait in the backlog. Slow-client stall is open (R-A) |
| T-21 | TB4/8 | Redirected or shared TEMP exposes documents; Windows ignores tempfile modes | SR-21 app-owned folders with protected ACL (current user and SYSTEM), verified at startup | P1-09 | IMPLEMENTED (Windows): db, tmp, backups, logs, webview; owner and access list checked, and every existing entry except under webview; checked with icacls. POSIX modes untested natively. The chosen data folder itself is not changed |
| T-22 | TB2 | Another process binds the same port and captures the token | SR-22 exclusive-use listening socket created by the launcher (other OSes: verify) | P1-06 | IMPLEMENTED (Windows) |
| T-23 | TB2 | Inherited variables select a debug settings profile | SR-23 product entry points force the profile and refuse DEBUG; dev profiles not packaged | P1-06 | IMPLEMENTED (entry points); packaging check P1-14 |
| T-24 | TB3 | Bridge gives the token to any loaded page, or a reload loses it | SR-24 credential added natively only for the app's own API fetches; never in JavaScript; reload keeps working | P1-08 | IMPLEMENTED (Windows) |

Later phases (add rows then): AI/RAG prompt injection (document text is data; no shell or file sending), model format and provenance, encrypted locker and recovery keys, offline entitlement, OEM golden-image identity.

## Open review findings
| ID | Severity | Open item | Due |
|---|---|---|---|
| F8 | Medium | Headless orphans fixed. Remaining: second-account pipe test; Calc and Impress link behaviour | P1-10 |
| G1 | Low | Slow-client connection exhaustion | accept (R-A) or revisit |
| G6 | Info | Fixed in P1-09 (suspended start closes the assignment window; tree exit confirmed; spawn error not masked; options allow-listed; no restart after unclean stop). Not re-reviewed | confirm at review |

Engineering `/metrics`: only the guard logic is tested. No runtime code issues a scrape credential, so a working lab scrape does not exist and is not claimed. When built, the credential must not appear in a URL or on a command line; a Prometheus `credentials_file` is acceptable only in the documented lab profile.

## Resolved in P1-08 (developer verification only)
F3: no token transfer to JavaScript (tests TEST-NAT-01, TEST-NAT-03). F11: the application works under the CSP in the real window; pywebview's own bridge is not used.

## Sandbox evaluation (T-10)
Update 2026-12-02 (ADR 0002, trial): a low-integrity token for the headless engine blocked ordinary file writes outside its folder, registry writes and memory reads of other processes, and children inherited the restriction. It did **not** block reading files, loopback or Internet network access, or terminating same-user processes. Document create, edit, save and reopen worked (17 of 18 runs). Evaluated only; **not adopted and not a sandbox**; SR-10 is not met.
`docs/adr/0002-engine-isolation-evaluation.md`. **No OS sandbox is implemented.** A no-capability AppContainer isolates but LibreOffice stalls in it. A low-integrity token ran the UNO round trip and blocked writes outside the work folder, but allowed reading user files and local connections: partial protection, not adopted, needs approval. Job objects only limit memory, process count and lifetime. Rule in force: the headless engine handles only documents the application creates from blank; **opening existing files is disabled** (`OPENING_USER_FILES_ENABLED = False`); nothing parses user files automatically.

## Known residual and open risks
- **R-J (new, measured 2026-12-02):** a **linked video in a PPTX or ODP file is requested over the network even with the hardened profile**, in the visible editor and the headless engine. The requester is Windows Media Foundation (user agent `NSPlayer/WMFSDK`) inside `soffice.bin`; LibreOffice's link and proxy settings do not govern it. Observed against a loopback test server only (not a packet capture). Opening existing files stays off, but a user can open such a file inside the LibreOffice window (R-G). Requester identified: `soffice.bin` itself (in-process Media Foundation: `mfplay`, `mfnetsrc`, `mfnetcore`), not a brokered system process (one sample). Needs a control outside LibreOffice's settings: ADR 0004 (firewall rules, not installed). Tests: TEST-SEC-34/35, strict expected failures; they use loopback, which Windows Firewall does not filter, so **they cannot show the firewall working**: only the VM capture can.
- **R-K (new):** external-content blocking is verified for XLSX, ODS, PPTX, ODP (each with a permissive control that did fetch) with the exceptions in the Writer rows of the test results; INCLUDEPICTURE, attached remote template, and linked sections have **no working control in some paths** and are unproven. altChunk, frames and OLE links are untested.
- **R-L (new):** LibreOffice crashed intermittently (about 1 in 18 headless runs at low integrity; 5 runs in the link tests at normal integrity) while rendering or editing synthetic documents. Cause not investigated. It shows the engine is not robust against all inputs, which matters before parsing user files.
- **R-M (review L2, M7):** profiles that hold recovery data are now preserved (bounded: 10 sets, 512 MB, 30 days; newest never pruned) instead of deleted. **Not verified end to end:** LibreOffice-written recovery data could not be produced in automation; there is no user restore path and no notice yet.
- **R-N (new):** the validator is one default-deny layer. It refuses some legitimate documents (unlisted part types, ODF charts and objects, Zip64, XML parts over 32 MB) and has not been fuzzed or tested against Word-, Excel- and PowerPoint-made files. LibreOffice may interpret structures differently from the validator in ways not yet measured.
- **R-O (new):** firewall rules are path-based, need administrator once (installer or OEM image), cover neither SMB nor the DNS Client service's lookups, and do not filter loopback. A LibreOffice update to another folder, or Group Policy that ignores local rules, makes the product report `ineffective` and refuse to open user files. The status check has not run against real installed rules.
- **R-P (new):** the editor opens the original file after a hash check, not a validated copy (review M2); the start-up window remains.
- R-B: the Windows file dialog is operating-system UI in the application process. If a user types a URL or browses to a network location, Windows may connect, outside the webview's network restrictions (T-16). UNC and mapped-drive results and download-cache copies are refused afterwards, but the connection has already happened; a download saved elsewhere would be accepted. Test in P1-14.
- R-C: WebView2 offline arguments and settings are defence in depth. A one-moment socket sample of its processes showed no non-loopback connection; this is **not** a network capture (P1-14).
- R-D: administrator WebView2 policies in the registry can override settings (administrators are out of scope).
- R-A (G1): any local process, without a token, can occupy all server connections by sending bytes slowly and stall the UI. Availability only; not runtime-tested.
- Port exclusivity (T-22) is verified on Windows only. Waitress sets SO_REUSEADDR on POSIX; Linux and macOS need native tests before any claim.
- Waitress's own protocol-error replies are plain text without the application's headers or error shape (they carry no Server header in tests).
- The worker job object is not a sandbox. Linux and macOS have no process supervision, so process jobs fail there.
- Same-user processes: can see the pipe name on the soffice command line and a UNO connection allows code execution as that user (T-12).
- No OS sandbox exists (T-10); see below. Linux and macOS need separate designs.
- **Update 2027-01-01, Linux parser sandbox:** the three statements above about Linux predate `jobs/linux_worker.py`. PDF workers on Linux x64 now limit themselves with Landlock (ABI 3 or newer), a seccomp filter and resource limits before they read their request, and nothing runs if that fails. A hostile worker was refused every forbidden action tried on hosted Ubuntu 24.04 (run 53097015052). Residual: same user and kernel; the filter is a list of refused calls, so a new kernel call is not refused until it is added; x64 only; other distributions, a packaged build and an independent review are NOT RUN. The editor has no sandbox on Linux. Recognition on Linux loads Tesseract's library inside this sandbox instead of starting a program; the system's copy is used only if the library, the English data and every folder above them belong to root and nobody else can write there. The sandbox may also read `/usr/share/tesseract-ocr`.
- WebView2 and LibreOffice may attempt network access by themselves (T-16): only sampled sockets of the headless engine (none seen). The interactive editor is unmeasured.
- R-E: the native editor runs outside the job object and keeps running after the application closes, on purpose (unsaved work). It parses files with the user's rights.
- R-F: between the last checks of a document (path, and for new files the content hash) and LibreOffice opening it, it could be swapped.
- R-G: the application cannot open existing files, but inside the LibreOffice window the user can open any local or remote file, use Open Remote, drag and drop, or follow help links. Impress and Draw have no link-update setting applied, and the editor uses the user's normal temporary folder (J8).
- R-H: a read-only client of a headless engine's UNO pipe can consume connections until the job times out (J3, availability only).
- R-I: after an editor crash, the next launch uses a new profile and LibreOffice shows "Document in use" for the left-over lock file.
- Dependency checks cover Python/npm advisories only, not native libraries.

## Owner approval
Only the owner (Innovative AI Solutions) completes this section. The assistant must not mark it approved.

Decisions requested:
1. Accept the scope, attackers and the exclusions (compromised OS or administrator; same-user malware).
2. Accept the session design (per-launch bearer token added natively by the desktop shell, never visible to JavaScript, no bridge, no cookies; relies on version-pinned pywebview hooks).
3. Accept R-A (slow-client stall, availability only) as a documented residual for Phase 1, or require mitigation.
4. Accept that no OS sandbox exists (T-10) and the rule in force in ADR 0002 (no automatic parsing of user files); choose an ADR 0002 option before conversion, preview or batch features.
5. Accept or reject the open F8 items (other-user pipe test, link-blocking behaviour, and the linked-video finding R-J). **Owner decision recorded 2026-12-02: R-J is not accepted; enforceable network isolation is to be pursued.** P1-10 stays open.
7. Accept R-E to R-I. State the conditions for turning the opening of existing files on again.
6. Accept R-B (the OS file dialog can connect to a network when the user directs it) pending P1-14 evidence.

| Field | Value |
|---|---|
| Decision (approve / approve with conditions / reject) | PENDING |
| Approver name and role | PENDING |
| Date | PENDING |
| Reviewed version (git commit) | PENDING |
| Conditions | PENDING |

## v0.10 addendum: working copies, macros, isolation (2026-12-02)
| Item | Status |
|---|---|
| Working copies (ADR 0003): editor opens a private copy; explicit atomic save-back; identity, conflict, backup, Save As, discard | **Verified** with the real LibreOffice for saved edits (TEST-WC-*); recovery of unsaved typed text **not verified** (LibreOffice wrote no recovery data under automation) |
| Network gate on every launch including creation | **Verified** with synthetic policy data; effective enforcement by installed rules **NOT RUN** (no VM) |
| Macro handling (ADD-001): classified and inventoried, never executed | **Verified**: execution cannot be enabled by any code path; macros are not silently removed (ODF Basic byte-identical); genuine VBA preservation **NOT RUN** |
| Macro isolation boundary | **FAILED in the product** (a macro can read and write outside and reach the network); restricted-token experiment blocked file effects only, for user-only ACLs; network not restricted by it; **not adopted** |
| Validator macro mode | Hardened after review 4 (relationship- and type-driven VBA detection, Basic/Dialog XML guarded, linked libraries and non-document script URLs refused); LibreOffice behaviour for linked libraries **unmeasured** |
| Residual risks | Same-user malware; SMB/DNS outside program rules; VBA import parsing by LibreOffice (NEW-9); backups lifecycle (NEW-5); per-session locking (L-5); ADS/MOTW and hard links lost on save-back (L-7) |
| Phase 1 blockers | Firewall install and capture on a VM; boundary decision (ADR 0005); owner approval of this model; independent review; real-window UI review |
| Commercial blockers (not claims) | VAPT, RITES, GeM, Microsoft compatibility: none done or claimed |
This model is **not approved**; approval is the owner's.

## Addendum 2026-12-03 (not approved): configured storage, text-to-DOCX, packaged workers
- **Configured data folder (`IOAI_DATA_DIR`)**: untrusted input. Refused: relative, UNC, non-fixed drive, link or junction, under the OneDrive variables, missing parent, existing non-private contents. No fallback. Residual: the parent folder's owner and permissions are not checked (another account that owns a parent could rename the folder or race a junction); other sync clients and 8.3 names are not detected; `--data-dir` skips these checks.
- **Development storage root**: used only after an ownership and access-list check; a marker file alone is not trusted. D:\ grants Authenticated Users Modify, so the root has its own protected list (user and SYSTEM).
- **Generation**: user text is bounded, free of control characters, passed on the worker's standard input, inserted literally and compared with the saved XML (DOCTYPE refused). Job records hold a random reference, not the text. The text reaches disk only in the private job folder and the chosen output; a work folder that cannot be removed keeps it until the next start. Creation gate unchanged: verified network protection is required.
- **Packaged build**: workers are the application itself in `--worker` mode, accepted only when frozen and only for two named modules. The package is unsigned; the install script checks hashes shipped beside the files, which detects corruption, **not** tampering.

## Addendum 2026-12-05 (not approved): PDF and picture input
- **New input:** PDF, PNG and JPEG files chosen by the user, parsed by pypdf, PDFium (native) and Pillow (native).
- **Threats:** memory-safety faults in native parsers leading to code running as the user; decompression and size bombs; oversized page or picture dimensions; hostile names inside the document; replacing an existing file.
- **Controls:** worker process with memory, process-count and time limits; size, page, picture and output limits; pictures restricted to PNG and JPEG decoders; ZIP entry names generated by the application; opaque file IDs from system dialogs; atomic publish that never replaces a file; inputs only read; no text or paths in logs or job results.
- **Not covered:** the worker is NOT a sandbox (same user, file and network access remain). Therefore `PDF_USER_FILES_ENABLED = False`: the product accepts no user PDF or picture until the isolation gate passes. PDFium is built without a JavaScript engine according to its distributor: not verified here. pip-audit does not cover the PDFium binary; native advisory review NOT RUN.

## Addendum 2026-12-05 (not approved): text recognition and the development test mode
- **Input:** user PNG, JPEG and PDF parsed by PDFium, Pillow and Tesseract (native) in the limited worker. Same residual as PDF input, so `OCR_USER_FILES_ENABLED = False`.
- **Language data** in the application's own folder is user-writable: it is used only if its SHA-256 equals the pinned value, and the checked bytes are copied into the job folder.
- **Outputs:** DOCX, TXT and XLSX written from the edited text; XLSX cells are inline text (no formulas); existing files are never replaced. Recognised text is kept in memory only (five results), not in the database or logs.
- **Development test mode:** a developer script replaces the service class in its own process; it accepts only files whose digest matches files it generated. Not packaged, and no product code, setting or request reaches it.

## Addendum 2026-12-07 (not approved): parser container; PDF and picture input switched on
This replaces the "not covered" and "`..._USER_FILES_ENABLED = False`" statements of the two 2026-12-05 addenda on PDF and text recognition.
- **Boundary (new):** pypdf, PDFium, Pillow and Tesseract read user files only inside an AppContainer with no network capability, in a job object with memory, process, processor-time and user-interface limits plus a disk limit watched by the application, on copies in a folder of their own (ADR 0006). SR-10 is addressed for these parsers only; **it stays open for LibreOffice**.
- **Gate:** the tools are offered only after a self-check on the running computer; any failure refuses files before a dialog opens.
- **Internal review (read-only AI agent, not independent):** no direct escape found. Fixed with TEST-ISO-09..11: size limits on files read back by the application, disk limit per job, checks of returned values, retry of a failed self-check, container entry removed from job folders, nothing used if a job's processes cannot be confirmed gone.
- **Residual:** UDP send and listening sockets unverified; drives without access lists (FAT32, exFAT) not protected by this; the self-check's network step covers loopback only; parser output is untrusted content; other users and clean machines NOT RUN. Native advisory review of PDFium and Tesseract NOT DONE. Independent review NOT DONE.
- **Installer:** grants one private capability read and execute on `<install>\app`.

## Addendum 2026-12-05 (not approved): Locker, signed documents, bundled recognition
- **Locker:** AES-256-GCM in chunks, key from scrypt (N=2^17, r=8, p=1), password of at least 10 characters. Chunk order and truncation are authenticated; nothing is published unless every chunk verifies. The password crosses the authenticated loopback request once and is not stored or logged; it can remain in process memory and the page until overwritten. The original file stays in clear. Independent review NOT DONE.
- **Signed licences and manifests:** Ed25519 with the purpose inside the signed bytes. No trusted key is compiled in, so everything is refused. Key custody, rotation and revocation are undecided. The latest-date and sequence values a caller must keep are not yet stored by the product.
- **Packaged recognition:** Tesseract copied into the application folder is as trustworthy as the application's own files (a per-user install is writable by that user). Native advisory and licence review of its libraries NOT DONE.

## Addendum 2026-12-07 (not approved): offline translation (ADR 0007)
- **New inputs:** text typed or pasted by the user (authenticated request, at most 5000 characters) and the optional model files.
- **Controls:** model files are loaded only when each matches a SHA-256 compiled into the application; translation runs in a job-object-limited process; text and results stay out of the database and logs; the worker's output is size and type checked.
- **Not contained:** the translation process is not an AppContainer. A defect in CTranslate2 or SentencePiece reachable by typed text would run as the user. Whoever can modify the installed program can replace both the pins and the files.
- **Integrity:** a wrong translation is a data-integrity risk (amounts, parties). Mitigation is the machine-draft notice and the number-difference warning; neither detects a wrong word.

## Addendum 2026-12-08 (not approved): editor-protection setup
- **New privilege boundary:** the unelevated application (or installer) asks Windows to run one PowerShell as administrator to add or remove the product's firewall rules.
- **Controls:** Windows consent prompt; fixed action list; script checked against a pinned SHA-256 and passed in memory; system module path only; LibreOffice folder taken from the application's own detection (installer: the Program Files folder Windows names), never from the request; success only if the unelevated check then reports `protected`.
- **Residual:** the application and installer files of a per-user install can be changed by that user or by malware running as them, which could then ask for elevation with other content; the prompt shows PowerShell, not this product. A signed, machine-wide installation with a signed helper is needed before release.
- **Residual:** the rules also restrict the user's own use of the shared LibreOffice (ADR 0005 D2).
- **Check corrected:** the verification required a status value Windows never returns, so it could not succeed. Corrected against real rule properties; first run against the product's own rules is still NOT RUN.
- **Only the application's own check decides "protected".** The setup script's own status output is looser and is not used for that decision by the application.
- **Third-party firewalls:** a registered, switched-on product makes the check report `ineffective`. Not exercised with a real product.

## Addendum 2026-12-08 (2): installing offline updates (not approved)
Boundary: a signed package chosen by the user replaces program files after the application closes.
Controls: Ed25519 signature, rising sequence and version, file hash, all checked again just before use; the installer of the current copy runs, not one from the package; no installation from an elevated program; no new import while one waits; recovery and cleanup delete only package-owned names. Tests TEST-UPD-01..07 and `scripts/qa/installed_update_check.py`.
Residual: unpacked files can be changed by the same user before the application closes; the wait is on a process id; a manual installer run may downgrade; no production key or code signing exists. Internal AI review (five medium findings fixed), not an independent assessment.

## Addendum 2026-12-08 (3): offline writing assistant (not approved, ADR 0008)
- **New inputs:** typed text, the text of a chosen document, saved conversations, and a 1.3 GB third-party model with a native runtime.
- **Controls:** every runtime and model file is pinned by SHA-256 and an unlisted library stops it; the runtime runs only inside the parser container (no network capability, no child processes, job limits); the model has no tool or file interface and nothing acts on its output; documents are read inside the container and XML document types, including UTF-16 ones, are refused; chat control words are stripped from all input; the answer is rendered as text with no HTML or links; export only creates a new file; history is encrypted with Windows data protection; temporary prompt files are removed after use and at start.
- **Tests:** `tests/engine/test_assistant.py` (TEST-AI-01 to 15); `scripts/packaging/verify_alpha.py` (damaged add-on and unlisted library refused).
- **Residual:** prompt injection in a document can still make an answer wrong or misleading; a defect in llama.cpp reachable by prompt or model has the container's rights, not a proof of safety against a kernel or broker defect; any program running as the user can decrypt the history; text may remain in the page file; whoever can modify the installed program can replace both pins and files.
- **Integrity:** wrong formulas, figures or wording are a data-integrity risk. Mitigation is the visible caution and that nothing is applied automatically.
- **Review:** focused self-review on 2026-12-08 found and fixed four defects (UTF-16 document type bypass; library added after verification not noticed; temporary folders not removed after a crash; a large or failed save could lose a conversation). **No independent review.**

## Addendum 2026-12-14 (not yet reviewed or approved by the owner as part of the model)

- **Charts in the restricted editor.** `DisableActiveContent=false` there only (owner decision; ADR 0005 addendum). OLE and
  DDE files are refused by the validator before opening. Residual: objects a person pastes or inserts; a validator gap is
  no longer backed by this setting.
- **PDF export of a working copy** (new boundary: LibreOffice reads an edited copy). Same gates as "open again" (opening
  enabled, network verified), structural validation of the bytes exported, restricted headless engine that sees only a
  private work folder, hardened profile (`DisableActiveContent` stays on), new file only. Files with charts are refused,
  because that profile would leave the charts out. Negative tests: TEST-PDFX-02, 03.

## Addendum 2026-12-17: embedded editor control channel (not approved; owner decision and independent review pending)

Trust boundaries added by editing documents in the application window (ADR 0009, revision 2026-12-17). Blocker: B19.

| Threat | Control | Evidence | Residual |
|---|---|---|---|
| Same-user program sends `--accept` over LibreOffice's instance pipe and takes over the editor through UNO (reproduced) | Instance pipe access list set to SYSTEM plus OWNER RIGHTS read-control as soon as it appears, for each process of the launch; no document before that | TEST-EMB-22 (refused), TEST-EMB-25 (control: succeeds without the lock) | Interval between pipe creation and the lock; a handle opened in that interval |
| Same-user program sends commands to the in-process agent | Anonymous pipe handles duplicated into the suspended process; no named endpoint; allowlisted commands and arguments | TEST-EMB-20 to 24 | Same-user debugging, handle duplication or code injection into the process |
| Document user reaches LibreOffice file dialogs or other windows | Dispatch interceptor, disabled command list, key handler for Ctrl+O and Ctrl+N | TEST-EMB-23, 24 | Commands outside the tested list; other LibreOffice versions |
| Application dies with unsaved work in the editor | Agent writes a recovery copy in the launch's private folder and ends the process | TEST-EMB-26 | The copy of an untitled document is not yet offered in the UI |

Not claimed: protection against arbitrary malware running as the same user. Opening existing files, macros and the network gate are unchanged and stay closed.

## Addendum 2026-12-18: bootstrap code and cookie session (ADR 0010 D1)
New trust boundary: `GET /launch?code=` (loopback only, through the same Host, method, Origin and size checks as every route).
Assets: the cookie session (HttpOnly, SameSite=Strict, session cookie, bound to the launch and the client's User-Agent, at most
4, lost when the launch ends). Threats and controls: replay (code is single use, digest only kept, 30 s); guessing (128-bit code, five
wrong attempts cancel it); cross-site request forgery (cookie accepted only with `X-IOAI-Request: 1`, which a cross-site page cannot
send because no CORS preflight is ever approved; SameSite=Strict; Origin required on POST); DNS rebinding (Host check unchanged);
script theft (HttpOnly; nothing credential-like in URLs after the 303, in JavaScript or in logs: TEST-SEC-30..); another local user or
program (loopback port is not a boundary against the same user; the code never leaves the process that opens the window; the cookie
store is the web view's private profile). Residual: same-user processes can still connect to the loopback port and could read the
web view's private storage if they run as that user; no claim is made against arbitrary same-user code. Not yet reviewed
independently; no shell calls `issue_bootstrap_code()` yet (the Windows shell keeps the native header). Tests: `tests/security/test_bootstrap_cookie.py`.

## Addendum 2026-12-30: recent file facts, locate and show in Finder (independent review pending)
`GET documents/recent/` now examines listed files. Controls: the document path rules (no links, UNC, devices or traversal);
macOS and Linux paths below attached-volume folders are not examined, so a listing does not contact a share mounted there; only size,
change time and absence are returned, never a path. `POST documents/recent/locate/` changes a list entry only to a file the
user picks in the system dialog, of the same type; nothing is read or opened. `POST documents/recent/reveal/` (macOS only)
takes a list ID, never a path, and runs `/usr/bin/open -R` with a fixed argument list and no shell; `-R` selects the file in
Finder and does not open it. Residual: a share mounted outside those folders, and a check-to-use race on the path.
Tests: `tests/contract/test_maintenance_api.py`. Opening documents and macros is unchanged and stays closed.

## Addendum 2026-12-31: more live editor commands on Mac

The live editor's allow-list grew by about 50 fixed commands (formatting, tables, notes, comments, tracked changes, shapes, worksheets). The boundary is unchanged: the view names an operation, and the service builds the engine arguments itself.

- Colours, borders, page sizes and columns are positions or pairs checked against a fixed list. No colour value, command name or dispatch JSON is accepted from the view.
- Comment text is limited to 500 characters and control characters are refused. Watermark text and worksheet names accept only letters, digits, spaces and a few marks.
- No command for macros, links, external data, embedded objects or fields other than page numbers was added.
- Negative tests: `test_refuse_invalid_ribbon_arguments`. Documents made with the new tools were also passed through the recovery validator.
- Residual risk: more engine code can now be reached from the view. It still runs in the existing sandboxed helper. Independent review: pending.

## Addendum 2026-12-31: translator documents, vault Keychain, recent-file actions (independent review pending)

- **Picked TXT or DOCX for translation (Mac).** The file is untrusted. It is copied into the verified worker sandbox (no network, no child processes) and only read. The reader bounds its size, refuses XML that declares a document type, and refuses more than 20,000 characters. It returns text and a paragraph format from a fixed list; the service checks both again. The file never reaches the office engine. Elsewhere the function is off.
- **PDF of a translation.** The engine gets only a DOCX that this application has just written from that checked text. Residual: text chosen by the author of a hostile file reaches the engine as plain paragraphs, inside the existing sandbox.
- **Opening the vault with the Mac's Keychain.** Off by default. Turning it on needs the open vault. The vault's master key is stored encrypted under a random key held in the login Keychain. This is weaker by design: anyone using the signed-in account, and possibly other programs of that user, can then open the vault without the password. The screen says so. Turning it off removes both parts.
- **Several files at once.** At most 100 for each choice; each passes the same path and type checks; the reply names files, never paths.
- **Recent files.** The list now also returns the name of the containing folder, not the path above it. Duplicate copies bytes to a new file and never replaces one. Open from the list uses the same encrypted receipt check as "Reopen": only a file this Mac's editor saved, unchanged. ADR 0003 is unchanged.
- **Temporary files.** The locker's are mode 0600 beside the target and removed on success or failure. Residual: a sudden stop while saving a readable copy can leave a partial file.
- Tests: `TEST-VLT-08` to `11`, `TEST-TRN-10` to `12`, `tests/contract/test_maintenance_api.py`, `tests/native/test_macos_parsers.py`, `test_reopen_and_duplicate_from_the_recent_list`.

## Addendum 2026-12-31: PDF, OCR and recovery additions on Mac (independent review pending)

- **PDF changes** (watermark, numbers, notes, highlights, passwords, page pictures, several files at once) run in the existing parser worker: no network, no child process, only copies of the inputs. The view sends an operation name, small numbers and typed words; unknown fields are refused before any dialog.
- **Passwords and typed words** wait in memory under a random reference. The job record holds the reference only, and it is used once. The password reaches the worker on its standard input. Protection is AES-256. A password is removed only with the owner password, or with a password that opens the file with nothing forbidden; nothing is guessed. Python cannot reliably erase a password from memory.
- **Printing** (`POST pdf/print/`): the system's PDF code runs outside the sandbox, so it never gets the chosen file. The worker draws each page as a picture and makes a new PDF from them (100 pages at most). Residual: a worker taken over by a hostile file could write that PDF itself. The same is already true of the page previews shown in the web view.
- **Watermark letters** are drawn by the application because Hindi needs shaping; only the user's typed words are used, no file is read.
- **Searchable PDF** goes to a place chosen in the save dialog; an existing file is never replaced. The worker's text, certainty and word list are checked for type and size.
- **Office to PDF** accepts only files this Mac's editor saved and nobody changed (the same encrypted receipt check as reopening). Files from elsewhere stay closed (ADR 0003).
- **Recovery versions** use the same key and the same binding to their own file name as the copies, so one cannot be swapped for another. Automatic deletion is off unless the user sets a limit; open documents are spared.
- **Temporary folders** hold an unencrypted copy of an open document. Each run now has its own folder, and a start removes folders whose process is gone. Links are not followed. Between a crash and the next start the copy stays on the disk, readable by the same user.
- **Close and Quit** ask first while an editor holds unsaved changes. A sheet cell being typed and not yet applied is not counted.
- Tests: `test_pdf_tools.py`, `test_pdf_ocr_requests.py`, `test_ocr_pages.py`, `test_macos_parsers.py`, `test_mac_checkpoints.py`, `test_macos_closing.py`, `test_mac_live.py`.

## Addendum 2026-12-31: Mac templates, letters, drawing and slide effects

- **Rewriting finished files.** Margins, worksheet page setup, transitions, animations and ink on slides have no usable engine command. The service exports the open document from the sandboxed engine, changes one named part of that file with fixed text, and opens the result in a new sandboxed engine process. Only the engine's own export is rewritten, never a file the user picked. The view sends positions in fixed lists; ink is digits only (at most 60 lines, 500 points each, 30,000 characters). The old session stays until the new one has shown the document.
- **Letters.** The typed list is limited to 12 fields, 50 people and 200 characters a value. Values reach the engine as replacement text, not as commands. A letter is made only after the text of the working copy has been compared with the original, so one person's details cannot stay in the next letter. pypdf joins PDFs that the engine wrote a moment before. The list is kept in the window's memory and is not saved.
- **Built-in templates.** Generated by the service from text in the source; the view sends a name that is checked against the fixed list. No template file is read from disk.
- **The user's templates.** Encrypted with the Keychain key that protects recovery copies, bound to the file's own place, at most 50. Import follows the rule for opening: only a file this Mac's editor saved, unchanged, and accepted by the isolated validator. Export uses the system dialog and never replaces a file. Names cannot hold path characters.
- **Proposed file names.** The document's name is only a suggestion to the system save dialog. The path the user chose goes through the same output checks as before.
- **New settings.** Ribbon layout and favourites are bounded lists of short plain names. The view ignores a name it does not know, and none is used as a command by the service.
- **Negative tests:** `tests/contract/test_mac_templates_api.py`, `tests/contract/test_maintenance_api.py`.
- **Residual risk:** the parent process rewrites XML inside the engine's own export, so a hostile document that reached the engine could shape that input. Documents from elsewhere stay closed (ADR 0003). Someone using the same Mac account can read the templates through the application. Independent review: pending.

## Addendum 2026-12-31: Writer, Sheets and Slides tools on Mac (independent review pending)

- **More commands.** Each has a name in a fixed list and checked arguments. Steps that only the service uses are refused when the view asks for them. Changes to protected or validated cells are refused before the engine sees them.
- **Save to the same file, rename.** The service remembers the file chosen in a system dialog and its digest. It writes only if the file is still the one it saved or opened. The view never receives or sends a path.
- **Other formats.** ODT, RTF, TXT, ODS, CSV and ODP open only with a receipt: byte for byte what this Mac's engine wrote. One changed byte is refused. Files from elsewhere stay closed (ADR 0003).
- **Sound and video.** Chosen in a system dialog, limited in size, and checked for type. The validator accepts them only under `ppt/media/` with a matching type, and accepts one fixed play action. The content policy now has `media-src blob:`, so the view plays bytes it was handed and cannot load media from an address.
- **Spelling** uses the macOS checker in the application's process. The application sends nothing to a network service for it.
- **Engine signature.** See the performance addendum of 2026-12-31 below, which replaces the earlier rule.
- **Negative tests:** `tests/contract/test_mac_tools.py`, `tests/native/test_mac_tools.py`.
- **Residual risk:** macOS media decoders handle a file the user picked. Independent review: pending.

## Addendum 2026-12-31: performance changes on Mac (independent review pending)

- **Engine signature.** The full signature check runs in the background three seconds after the start and before the first document. It is repeated when the path, inode, size, mode or either time of any of the engine's files differs from the checked state; that comparison is made before every document, also when a file is reopened after a rewrite. Residual: someone who can write to the application and restore the change time (which needs administrator rights) would be missed until the next start.
- **Worker sandbox probe.** Once per process instead of before each use. A failed probe is tried again and nothing runs without a passed one.
- **Validator.** On Mac the shared `validate_isolated` now runs in the sandboxed worker and refuses the file when the worker fails.
- **Developer checkout.** The worker profile may also read the Python library folder. In the packaged application that folder is the bundled runtime, as before.
- **Pasted tables.** Several rows are sent to the worksheet as an HTML table that the service writes. Every character is escaped, so markup in the clipboard stays text. Cells that begin with `=`, `+` or `@` are still refused, and the view cannot ask for this operation.
- **Job pages.** `jobs/pages/<number>/` takes 1 to 99 only and needs the same launch token.
- **Negative tests:** `test_mac_editor_rows.py`, `test_mac_bundle_layout.py`, `test_efficiency.py`, `test_macos_parsers.py`.

## Addendum 2026-12-31: Mac accounts and package (independent review pending)

- **Accounts.** Data, logs, caches, recovery copies, the locker and Keychain entries belong to one macOS account. The data folder is created with mode 0700, and nothing is written to a shared place. Test: `tests/security/test_mac_accounts.py`. It uses two home folders under one login, not two real accounts.
- **Script bridge.** The window library installs a message handler even when it is not used. The application replaces it with one that ignores every message. The test includes a control in which the library's own handler does pass the call on.
- **Package.** The build refuses native code that loads libraries from outside the application, and works out the oldest macOS version from the files inside. The application carries its component list and license texts.
- **Isolation of the package.** The editor helper refuses to work without its sandbox. The packaged application ran with developer tools and the internet denied by an outer sandbox. Its open files and sockets were its own, and its sockets stayed on this computer. Test: `tests/native/test_mac_package.py`.
- **Open:** Developer ID signature, notarization and stapling, so Gatekeeper rejects the package today; macro boundary, not tested because macros may run only on a separate test machine; a second real account; a clean Mac; legal license review; owner approval of this model.

## Addendum 2027-01-01: live editor on Ubuntu and Windows
Draft, by the author; not independently reviewed. Design, walls and remaining risks: `docs/adr/0014-live-editor-on-windows-and-ubuntu.md`.

- **New surface:** a private LibreOffice per document on both systems, loaded as a library after the walls are up; the system's print dialog; on Windows also the spelling checker and the call that shows a file in its folder.
- **Shown by tests on hosted machines:** the engine's process cannot read a file outside its folder, reach the network or start a process (`test_linux_worker.py`, the engine's own check, and on Windows Writer with every wall up). The PDF and recognition workers keep the walls of ADR 0006.
- **Not shown:** packet capture, Windows 11 on a real computer, Sheets and Slides on Windows, printing on Windows.
- **Unchanged:** files from elsewhere are not opened, and macros do not run.
