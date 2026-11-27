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
The headless engine processes only documents the application itself creates from blank templates. A user's existing file is opened only in the native LibreOffice window, on that user's explicit action. No automatic conversion, preview, indexing or batch processing of user files.
