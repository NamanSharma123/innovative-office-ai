# Windows final security acceptance: record

Date 2026-12-29. Branch `feature/windows-final-acceptance`, from `main` = `develop` = `c687098`.

**Recommendation: keep secure opening disabled** (`OPENING_USER_FILES_ENABLED = False`). No gate that needs a lab,
a second account or an independent reviewer has been run, so there is no basis for enabling it.

This is the author's record. It is **not** an independent review. No packet capture was taken and there are no
packet findings or reviewer findings to report.

## Lab: not available
| Prerequisite | State on the computer used |
|---|---|
| Disposable Windows 11 x64 machine or VM | Missing. The computer is the owner's primary Windows 11 Home laptop |
| VM software | VirtualBox not installed; Windows Home has no Hyper-V Manager or Windows Sandbox |
| Licensed Windows media | None found or supplied |
| Disk space for a VM | 12 GB free on C:, 46 GB on D: (the readiness script asks for 40 GB free on the guest's system drive) |
| Memory | 16 GB installed, about 1.4 GB free when checked |
| Isolated test network and canary endpoint | Missing |
| Capture tool outside the guest (Wireshark/tshark) | Not installed |
| Standard-user and separate administrator test accounts | Not prepared |
| Independent reviewer | Not named |

Procedures to run once a lab exists: `collaborator-vm-package.md`, `external-content-capture.md`,
`cross-user-verification.md`, `windows-editor-acceptance.md`.

## Acceptance matrix
PASS = met with evidence. NOT RUN = nothing executed. BLOCKED = cannot start until something listed exists.
"Host tests" are automated tests on the primary laptop with no LibreOffice installed; they do not satisfy a gate that
needs the real engine.

| Item | Result | Basis |
|---|---|---|
| G1 validator fixtures, fuzz, regression | NOT PASSED (partial) | Fixture tests passed; 20,000-case fuzz run clean (below). `test_validator_corpus.py` NOT RUN (needs the engine). No independent review of coverage |
| G2 macro fixtures in the visible editor | BLOCKED | Lab with the installed engine |
| G3 validator refusal of external content | PARTIAL | Host tests only |
| G3b no traffic with the validator bypassed | BLOCKED | Lab |
| G4 packet capture, clean VM | BLOCKED | Lab |
| G5 second account | BLOCKED | Lab and tester |
| G6 owner decision on the remaining isolation gap | OPEN | ADR 0003 asks for it after G1-G4 evidence. `progress.md` (7) notes a decision as received; this record does not rely on it |
| G7 security review, no open Critical/High | BLOCKED | Independent reviewer |
| G8 fidelity of normal documents in the real editor | BLOCKED | Lab |
| Engine integrity, firewall enforcement, IPv4/IPv6, TCP/UDP | NOT RUN here | Earlier developer probes on another computer (`progress.md`, 2026-12-21) showed TCP refused; UDP was not shown |
| DNS, SMB, WebDAV, linked resources, loopback | NOT RUN | Lab |
| Child-process and macro restrictions, B19, B22 with the real engine | NOT RUN | Lab. B19 residuals stay open |
| Rule tampering detection, repair, removal, rollback | NOT RUN | Lab. Host tests of the rule evaluation only |
| Standard-user operation | NOT RUN | Lab |
| Open, render, edit, save, reopen DOCX/XLSX/PPTX; Recent; Ctrl+O; original preserved; external change; multi-document | BLOCKED | The gate above. Host tests with a fake editor session only |
| ODF opening in the editor | NOT IMPLEMENTED | The validator accepts ODF; the editor `open` command takes only DOCX, XLSX, PPTX |
| Legacy formats | Refused by design | ADR 0003 layer 2 |
| No separate LibreOffice window | NOT RUN here | Lab |
| Install, WebView2, engine and protection setup, repair, upgrade, rollback, uninstall, silent, OEM | NOT RUN | Clean machine. No package was built (no Node, no packaging dependencies in the local environment) |

## Validator fuzz run
`python scripts/security/external_content/fuzz_validator.py <empty folder> 20000`, seeds 0-19999, 23 synthetic seed
files, code of `c687098` (validator unchanged on this branch), Python 3.14: 253 accepted, 19,747 refused, **0
exceptions, 0 accepted files with a remote reference** found by the script's own second reading. Two cases took 5.3 s
and 5.6 s while the test suite ran alongside; repeated idle, both took 0.65 s. This is mutation testing without
coverage guidance, and the second reading only looks at XML that parses.

## `window_failed`
The local application log holds three `window_failed` events (2026-12-19), each while `pythonnet` was loading the
.NET runtime (`edgechromium.py` > `clr.py` > `netfx.py`). The message then told the user to check WebView2, although
a WebView2 runtime folder is present on this computer. A likely cause is Windows' "downloaded from the Internet" mark on
`Python.Runtime.dll`; **this is not confirmed**, because the build that failed was not found. The application now
reports `program_files_blocked` or `dotnet_bridge_failed` for this failure. It does not remove the mark.

## Other findings
- Some launcher and storage tests fail where `%TEMP%` is shared with other accounts; the product refuses a data folder
  there, as designed. Details of the computer are kept out of this record.
- The test suite cannot run from a checkout under `Documents`: the personal-folder tripwire blocks the project's own
  files. It was run from a clone and a copied virtual environment outside `Documents`.
