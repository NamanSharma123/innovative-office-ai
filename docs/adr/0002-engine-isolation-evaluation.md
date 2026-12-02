# ADR 0002: OS isolation of the LibreOffice engine — evaluation
Status: **Evaluation only. No decision taken; owner approval is required for any architecture change.** 2026-11-27.

## Experiment
A temporary per-user AppContainer with **no capabilities** (created and deleted by a scratch script; not product code), a work folder granted to its SID, synthetic files only. LibreOffice 26.8.3.1 from its normal install folder, Windows 11 build 26300, one run. Raw result (local): `reports/appcontainer-20261127/spike.json`.

| Probe from inside the container (LibreOffice's Python) | Result |
|---|---|
| Read a file outside the granted folder; list the user profile; write outside | blocked (access denied) |
| Write inside the work folder | allowed |
| Connect to an external test address (192.0.2.1) | blocked (WSAEACCES) |
| Resolve a host name | blocked |
| Connect to a loopback listener of the parent | did not connect (timed out) |
| Create a named pipe in the global namespace | blocked |
| Create a named pipe under `\\.\pipe\LOCAL\` | allowed |
| UNO round trip (client and `soffice` both inside) | **FAILED: no output, killed after 150 s** |
| `soffice --headless --convert-to pdf` inside | **FAILED: no output, killed after 150 s** |
| Control: same UNO round trip outside the container | passed (DOCX, XLSX, PPTX written; Hindi text reread; exit 0) |

## Conclusion
- AppContainer gives real OS isolation for the properties tested, unlike a job object, which only limits resources and lifetime.
- **LibreOffice did not work in it as configured, so it cannot be adopted now.** The cause was not diagnosed. One hypothesis, unverified: LibreOffice's own start-up pipe uses the global pipe namespace, which the container denies. Other candidates: environment or profile folders, COM or registry access.
- Parent-to-container UNO over a named pipe was not tested.

## Options for the owner
| Option | Isolation | Cost and risk |
|---|---|---|
| A. Diagnose AppContainer / LPAC further (tracing, per-folder grants) | strongest if it works | open-ended; may be impossible without patching LibreOffice, which is not permitted by this project's approach |
| B. Restricted, low-integrity token plus job object | blocks most writes; reads and network remain | smaller, compatibility unknown, weaker |
| C. Separate low-privilege local account | strong file separation | needs administrator setup; conflicts with standard-user daily use (V2-OFFLINE) |
| D. No automatic parsing of untrusted files | none needed for what the product does automatically | batch conversion, indexing and previews of customer files stay disabled |

Recommendation: keep D as the enforced rule now, and time-box option A before P2 conversion features.

## Rule in force until a sandbox is accepted
The headless engine processes only documents the application itself creates from blank templates. **Since 2026-12-01 the application cannot open a user's existing or recent file at all** (owner instruction); only the blank document it has just created is opened in the native window. Choosing a file does not make it safe. No automatic conversion, preview, indexing or batch processing of user files.

## Follow-up 2026-12-01

### Why AppContainer stalls (diagnosis, not proof)
Sampled during a contained conversion (`reports/appcontainer-20261201/diagnosis.json`): `soffice.exe` and `soffice.bin` start; the profile gets only 2 files; processor use stays near 0.3 s over 45 s; no visible or error window; **no LibreOffice pipe is ever created** (outside a container its instance pipe appears early). The first experiment showed the container denies named pipes outside `\\.\pipe\LOCAL\`, while LibreOffice's pipe names are global (observed `\\.\pipe\OSL_PIPE_<sid>_...`). Most likely LibreOffice stalls because it cannot create its pipe. Not confirmed with a debugger or call stack. If correct, it cannot be fixed without changing LibreOffice, which this project does not do.

### Low-integrity token (measured, one run; `reports/appcontainer-20261201/low-integrity.json`)
A copy of the user's token lowered to low integrity, inside a kill-on-close job; work folder labelled low.

| Probe | Result |
|---|---|
| UNO round trip: write DOCX, XLSX, PPTX and reread | **works**, exit 0 |
| Write outside the work folder | blocked |
| Read a file outside; list the user profile | **allowed** |
| Connect to a local listener; resolve a name | **allowed** |
| Connect to an external test address | timed out (not evidence of blocking) |
| Create global and local named pipes | allowed |

This is a real OS integrity restriction on **writing** only. It is not a sandbox: it does not protect confidentiality or restrict the network.

### Proposal (needs owner approval; not implemented)
Run the **headless** engine with a low-integrity token plus the existing job object, with its work folder labelled low and outputs copied out by the application. Benefit: a parser flaw could not modify the user's files, settings or startup items through ordinary writes. Limits: it could still read and, if the network allows, send data; the visible editor would stay at normal integrity unless saving elsewhere is redesigned; labels, WMI/COM escapes and compatibility with conversions need testing. No new dependency (Windows API through `ctypes`). Until approved and tested, and for any automatic parsing of user files regardless, option D (no automatic parsing) stays in force.


## Trial 2026-12-02: low-integrity headless engine (experimental; owner-approved for controlled development testing)
Status: **evaluated only. Not wired into the product, not a production security boundary, not a sandbox.** Code: `scripts/experiments/low_integrity/` (developer-only; the product does not import it). Evidence: `reports/low-integrity-20261202/` (`results.json`, `stability.json`, `stdout.txt`). One Windows 11 machine, LibreOffice 26.8.3.1, synthetic documents, new temporary folders, canary files only. No personal folder was accessed. The run made one DNS lookup and one empty TCP connection to example.com, created and removed one HKCU test key and one LocalLow test folder.

Method: the same probe is run twice, with an unmodified token (control) and with a low-integrity copy of the token, both inside a job object (600 MB, 8 processes). A "denied" counts only where the control was "allowed". A first version of this trial had invalid rows (my probe used LibreOffice's `sys.executable`, which is a directory; a pipe was busy), found by the controls and corrected before the table below.

| Property | Control (normal integrity) | Low integrity | Reading |
|---|---|---|---|
| Read a file outside the workspace; list a folder outside | allowed | **allowed** | no read protection |
| Create, change, delete files outside the workspace | allowed | **denied** | write protection works for ordinary file writes |
| Write inside own workspace, and inside **another** engine's workspace (also labelled low) | allowed | **allowed** | engines can modify each other's workspace; also LocalLow is writable |
| Registry write under HKCU\Software | allowed | **denied** | |
| TCP to a loopback listener; DNS; TCP to an external host | allowed | **allowed** | **no network restriction** (loopback, local network and Internet are not separated by this mechanism; the local network was not tested separately) |
| Open a parent's named pipe for reading | allowed | **allowed** | |
| Open a parent's named pipe for writing | allowed | **denied** | no write-up to a medium-integrity pipe |
| Open another same-user process for memory read | allowed | **denied** | |
| Open another same-user process to terminate it | allowed | **allowed** | |
| Child process created by the engine, writing outside | allowed | **denied** | children inherit the token |
| Process started through the WMI service | allowed (the started process wrote outside the workspace) | process **not seen to start** | **inconclusive**: not shown to be blocked |
| 1024 MB allocation under a 600 MB job limit; 12 children under a limit of 8 | refused | refused | job limits work the same at both levels (they are not a low-integrity feature) |
| Create blank DOCX, XLSX, PPTX through the product's `uno_worker.py` | works | **works** (3 full runs, 3 of 3 each) | |
| Edit with Hindi text and a formula, save, close, reopen, reread; independent parser (python-docx, openpyxl, python-pptx) | works | **works**: 17 of 18 runs (15 repeat runs and 2 of 3 in the full run); 1 crash (`DisposedException`) | LibreOffice also crashed at normal integrity in the link tests, so the crash is not shown to be specific to low integrity |
| Close the job while the engine runs | all processes ended | all processes ended; token level read from the running processes was `low` | termination works |
| Clean-up of the workspace | worked | **worked only after clearing a read-only attribute** | at low integrity LibreOffice left `.~lock.*#` (hidden, read-only) that blocked an ordinary delete and made the next headless load of the same file fail ("document in use"); cause not found |
| Temporary file isolation | not separately tested | TEMP/TMP point into the workspace; LibreOffice's temporary files were seen there; ordinary writes elsewhere are denied | **reads of other temporary folders remain possible** |
| CPU time, disk space, I/O rate | not limited | not limited | not tested |

### What this means
- Real, measured benefit: a flaw in the engine could not write ordinary files, startup entries or registry keys outside its labelled folders, and could not read another process's memory.
- Not provided: confidentiality (reads), network isolation (exfiltration, and the linked-video fetch), protection from other engines' workspaces, protection from same-user process termination, or CPU and disk limits.
- Requirement SR-10 (restricted native processes for hostile files) is **not met by this mechanism alone**, so it is **not adopted** and opening of existing files stays disabled. Combined with a network control outside LibreOffice (ADR 0003, layer 6), it would be one part of a design that still needs its own review.
- Open before any adoption: why LibreOffice leaves its lock at low integrity; the WMI result; per-job labelled folders instead of one shared label; a copy-in and copy-out design for user files; behaviour with large and malformed files; the visible editor, which is unchanged.
