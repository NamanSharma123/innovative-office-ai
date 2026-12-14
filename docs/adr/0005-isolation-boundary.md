# ADR 0005: Isolation boundary for LibreOffice (and the gate for macro execution)
Status: **Accepted for implementation and controlled testing (owner, 2026-12-08); not verified as a boundary.** First written 2026-12-02 as an experiment. See "Implementation of 2026-12-08" at the end. The approval does not change `OPENING_USER_FILES_ENABLED`, `ISOLATION_BOUNDARY_VERIFIED` or any macro setting.

**2026-12-04: the owner approved developing and evaluating the restricted-token design. It is not approved as a production sandbox.**

## Comparison for the owner (2026-12-03; no new measurements)
| Approach | Protects files | Protects other processes | Protects network | Works with LibreOffice | Cost to customer | Verdict |
|---|---|---|---|---|---|---|
| Restricted token + job object + firewall rules | Only folders private to the user (limit below) | Yes, as measured | Only through the firewall rules | Create and save measured; GUI features NOT RUN | No account or VM; Windows only | **Recommended to design, not yet a verified boundary** |
| Separate low-privilege account | Expected strong; NOT TESTED | Expected strong; NOT TESTED | Rules can be scoped to the account; NOT TESTED | NOT TESTED | Administrator setup; a way to start it without storing a password | Evaluate only if the first fails VM tests |
| AppContainer / LPAC | Would be strong | Would be strong | Yes | **No** (pipes cannot be created) | None | Rejected |
| Low integrity | Writes only | Partly | No | Yes | None | Insufficient |
| Windows Sandbox or VM | Strong | Strong | Yes | NOT TESTED | Not on Windows Home; heavy | Not acceptable as a requirement |

Opening existing documents and macro execution stay gated whichever is chosen. Test procedure: `../testing/isolation-verification.md`.

## Why
Addendum 001 allows macros only when a filesystem and process boundary, network enforcement and a policy mode are all verified. ADR 0002 showed that AppContainer cannot run LibreOffice and that low integrity protects writes only. ADR 0004 covers the network with program firewall rules. This ADR evaluates the missing piece: **a boundary for files and processes that works with LibreOffice 26.8.3 on Windows**, using measurements.

## Options measured on this machine (Windows 11, LibreOffice 26.8.3.1, one run each; synthetic files)
Probe results, with the unrestricted engine as the control (`reports/isolation-20261202/`; code in `scripts/experiments/low_integrity/`):

| What the engine process can do | Normal token (control) | Low integrity (ADR 0002) | **Restricted token** (new) |
|---|---|---|---|
| Read a file outside its granted folder | yes | yes | **no, for folders whose ACL grants only the user** (see the limit below) |
| List a folder outside | yes | yes | **no** |
| Create, change, delete a file outside | yes | no | **no** |
| Write the registry (HKCU) | yes | no | **no** |
| Write inside its own folder | yes | yes | yes (that folder only) |
| Write into **another** engine's folder | yes | yes | yes **if that folder was also granted** (one grant per engine removes this) |
| Open another same-user process for memory read | yes | no | no |
| Terminate another same-user process | yes | **yes** | **no** |
| Write to the parent's named pipe | yes | no | no |
| Network (loopback, DNS, external) | yes | yes | **yes** (not a token feature) |
| Start a process through WMI | yes | not seen | not seen (inconclusive) |
| Memory and process-count limits (job object) | yes | yes | yes |

A restricted token is created from the caller's own token with `DISABLE_MAX_PRIVILEGE`, restricting SIDs `Users`, `Everyone`, `Restricted` and the logon-session SID, and a **default DACL that includes the logon-session SID** (without it even `cmd.exe` fails at start with 0xC0000142: measured). The work folder is granted to the logon-session SID only. Program Files stays readable through `Users`. Control: without `Users` LibreOffice's Python cannot find its own DLLs (0xC0000135), which shows the restriction is real.

### LibreOffice behaviour under it (`reports/isolation-20261202/broker-trial.json`)
- **Brokered design works.** LibreOffice runs restricted; the **UNO client stays unrestricted** (a restricted client cannot write to LibreOffice's pipe, whose access list names the user SID: measured as a hang). Create, edit, save and reload of DOCX, XLSX and PPTX (Hindi text, a live formula) succeeded in 2.7 s, 0.7 s and 1.9 s; independent parsers read the files; the process tree ended on close; the work folder was removed.
- **Control for the claim:** the same LibreOffice started with a normal token **loaded a file outside the granted folder**; the restricted one **refused** it (`IllegalArgumentException`).
- **The visible editor window also appears** under the restricted token (about 19 s on this machine, as at normal level). File dialogs, typing, saving through the GUI, clipboard, printing and drag-and-drop were **not tested**.
- **Macros inside the restricted engine** (synthetic, harmless, through the scripting interface): file write outside the work folder **blocked**, canary read outside **blocked**, loopback HTTP fetch **still happens** (3 requests). Running a program from a macro and COM automation of external programs were **not exercised** on this development machine.
- Headless conversion by command line also works restricted (PDF in 7 s).

### Options not viable or not adopted
| Option | Result |
|---|---|
| AppContainer / LPAC | LibreOffice cannot create its global pipes (ADR 0002). Blocked |
| Low-integrity token | Writes only; reads, network and same-user process kills remain (ADR 0002) |
| Separate low-privilege Windows account | Strong file separation, and Windows Firewall can scope rules to an account. Needs an administrator to create it and a way to start a process as it without storing a password (a service would conflict with "no automatic startup service"). Not tested; needs approval |
| Windows Sandbox or a VM | Not on Windows Home, heavy; not acceptable as a mandatory customer dependency |
| Restricted token + job object + working copies + firewall rules | **Measured above. Recommended to take to design, with the limits below** |

## Proposed architecture (not implemented)
| Boundary | Mechanism | Evidence |
|---|---|---|
| Filesystem | Restricted token; one granted folder per engine instance (a private working copy and its profile); the broker copies in and out | Measured: outside reads and writes denied (control allowed) |
| Process | Job object (kill-on-close, memory, process count) around the restricted engine; the broker is a separate normal process | Job limits measured. **Starting other programs from a macro: NOT RUN** (ADD-001 s2.3(b) needs it) |
| IPC | UNO over the engine's named pipe, **client unrestricted** (the broker); nothing else is exposed; the pipe name is random per launch | Measured; same-user risks as ADR 0002 T-12 remain |
| Network | Program firewall rules for every LibreOffice program (ADR 0004). The token does not restrict the network | Measured: not restricted by the token. Firewall evidence: NOT RUN |
| Documents | Private working copy in the granted folder; no `File > Open` of other files is possible for the engine (it cannot read them); save-back by the broker (ADR 0003) | Measured: outside file refused |

## What this does **not** give
- It is **not a complete sandbox**: the engine still runs as the same user on the same kernel, so a kernel or token-handling exploit is outside it; its network access depends entirely on the firewall rules; SMB and DNS gaps of ADR 0004 apply; running programs from a macro is untested; the visible editor's GUI features under restriction are untested (dialogs and saving may not work as users expect: the user could not browse to files outside the grant, which is the intent, but also not to the network or other drives).
- Same-user malware, administrators and compromised OS remain out of scope.
- One machine, one LibreOffice version, one run. Results can change with updates.

## Macro execution gate (addendum 001)
`ISOLATION_BOUNDARY_VERIFIED` stays **False**. It can be set only by a reviewed change that includes: this architecture implemented and approved; tests that repeat the measurements above on a **clean test VM** including process spawn from macros, COM automation, `Shell`, `WScript.Shell`, and the visible editor; a packet capture with the firewall rules installed; and the owner's written approval. Until then macros are preserved and listed but never run.

## Needs your approval
1. Take the restricted-token boundary from experiment to design (a product change: a native launcher for the engine and visible editor; Windows only).
2. Whether to test GUI behaviour (dialogs, saving, clipboard, printing) under restriction on a test VM first.
3. Separate-account option: evaluate it, or drop it.
4. Linux and macOS: no equivalent has been designed or tested (candidates: namespaces and seccomp on Linux; the App Sandbox on macOS). Nothing is claimed.

## Evidence
`reports/isolation-20261202/` (`results.json`, `broker-trial.json`, `stdout.txt`); code in `scripts/experiments/low_integrity/` (`launch.py`, `evaluate.py`, `probe.py`, `broker_trial.py`, `broker_client.py`), developer-only and never packaged.

## Limit of the file-boundary measurement (review 4, NEW-10)
The "no" results were measured against folders created with private ACLs. The token keeps `Users` and `Everyone` as restricting SIDs, so files whose ACL grants those groups (for example a Users-readable file, `C:\Users\Public`, or many folders on a secondary NTFS drive such as `D:\`) are likely still readable or writable. **Not yet probed:** a `D:\` subfolder, `C:\Users\Public`, a Users-readable file. Until probed, the claim is limited to user-only ACLs.

## Addendum 2026-12-05: the PDF worker, and the locations not probed before
Experiment only (`scripts/experiments/low_integrity/worker_boundary.py`, evidence `reports/isolation-worker-20261205/`). One development machine, one run, synthetic files.

- **Files, restricted token:** a user-private folder and `C:\Users\Public` were unreachable. An ordinary folder on `D:` and a folder the `Users` group may read were **readable and listable**, not writable. The limit stated above is confirmed.
- **Worker:** with the interpreter in the user's profile the restricted worker does not start (access denied). With the interpreter, libraries and application code copied to folders granted to the logon session, the PDF `info` operation worked.
- **Design consequence (proposed, not built):** a restricted parser worker needs its program files in a location the token may read (a per-machine install, or a grant on the install folder), one granted work folder per job holding copies of the inputs, and a firewall rule for its executable. It still would not stop reading files that `Users` may read.
- **Not measured:** network, other-process access, Tesseract as a child, rendering and other PDF operations under restriction, the packaged executable.

## Addendum 2026-12-05 (2): the parser workers in a Windows AppContainer
Experiment only (`scripts/experiments/low_integrity/appcontainer_worker.py`, evidence
`reports/appcontainer-20261205/appcontainer-worker.json`). One development machine, synthetic files, no administrator
rights, per-user profile deleted afterwards. The control run (no container) comes first in every pair.

| Probe | Control | AppContainer |
|---|---|---|
| User-private folder, ordinary `D:` folder, `C:\Users\Public` | read, list, write | none of the three |
| Connect to a loopback listener | connected | no connection (timeout) |
| Connect to an outside address | timeout | refused by the system (10013) |
| Open the parent process's memory | opened | refused |
| Start a child process (`cmd.exe`) | started | **started** |
| PDF information and page rendering jobs | worked | worked |
| Tesseract started directly on a picture | worked | worked |
| Recognition job (product code) | worked | **failed**, `ocr_unavailable` |

- This closes the `D:` read finding **in the experiment**: the AppContainer, unlike the restricted token, could not
  read the ordinary `D:` folder.
- The recognition job fails although Tesseract itself runs, so the failure is in the product's own location check
  inside the container (inferred; the failing call was not isolated). Design: the unrestricted broker checks the
  location and hands the path to the worker.
- Child processes are limited by the job object, not by the container. Recognition needs one child; the PDF worker
  needs none and can have a limit of one process.
- Needed before this counts as a boundary: product launcher; program files granted by the installer; packaged
  executable measured; one work folder per job; memory, time and cleanup tests under the container; UDP, DNS and SMB
  probes; the same run on a clean VM; independent review. The gates stay closed.
- The visible office editor and the LibreOffice engine were not tried in an AppContainer. Nothing is claimed for them.

## Addendum 2026-12-05 (3): the two open items of addendum (2)
Same experiment, evidence `reports/appcontainer-20261205b/`.
- **Recognition:** works inside the AppContainer when the parent passes the checked Tesseract folder (`program`
  parameter of `engine.ocr:recognize`). The product does not pass it yet, because it has no AppContainer launcher.
- **Child processes:** with the child-process creation policy set to restricted, starting `cmd.exe` is refused (367)
  and PDF information and rendering still work. The worker must then be started detached: with a hidden console it
  failed at start (`0xC0000142`). Recognition needs one child (Tesseract), so it keeps the job-object limit instead.
- Proposed profiles: PDF = AppContainer + no children; recognition = AppContainer + process limit; LibreOffice =
  separate, not evaluated.
- Still open: product launcher, installer grants, packaged executable, memory/time/cleanup tests under the container,
  UDP/DNS/SMB, second account, clean VM, independent review. All gates stay closed.

## Decision requested from the owner (2026-12-08)
Nothing below is approved until you record it. Three separate decisions; each can be answered alone.

### D1. Network rules: approve the test-VM run
**Design (built, never applied):** program-specific block rules for the 29 LibreOffice programs (ADR 0004), set up from the Writer screen or `Install.ps1 -EditorProtection` with the Windows administrator prompt, verified by a read-only check, removable. Procedure: `../testing/firewall-network-isolation.md`, sections 4a to 10.
**Effect if the rules pass:** new blank documents and templates open in the editor window. Opening existing files stays off (`OPENING_USER_FILES_ENABLED`), macros stay off.
**Remaining risks:** SMB, name lookups and loopback are not covered by program rules; the rules also affect the user's own use of that LibreOffice; same-user malware and administrators are out of scope.
**To answer:** approve running it on a test VM, yes or no.

### D2. A private LibreOffice copy
**Problem:** the rules today name the LibreOffice in Program Files, which the user may also use for other work.
**Proposal:** ship a product-owned copy in a machine-wide, administrator-writable folder; rules then name only that copy and affect nothing else.
**Cost:** about 1 GB installed size (not measured), MPL-2.0 notices and source offer, a machine-wide installer, and security updates become our duty.
**Alternative:** keep using the shared installation and state the side effect (current).
**Recommendation:** private copy, before any release.

### D3. File and process boundary for opening existing files and macros
**Design:** restricted token plus job object around LibreOffice, one granted folder per document holding a private working copy, an unrestricted broker that copies in and out and drives UNO, with the D1 rules for the network. Approval of 2026-12-04 covered developing and evaluating it, not production use.
**What it would protect:** files whose access list names only the user; other processes of the user.
**What it would not:** files readable by `Users` or `Everyone` (including many folders on a second drive: confirmed); the network; kernel flaws. Process starting from a macro and the visible editor's dialogs, saving, clipboard and printing are untested.
**Alternatives:** a separate low-privilege account (stronger separation, needs administrator setup, untested); Windows Sandbox or a VM (strong, not on Home editions); AppContainer (rejected: LibreOffice cannot run in it).
**Mandatory acceptance before either gate opens:** `../testing/isolation-verification.md` ISO-01 to ISO-06 on a clean VM with capture; D1 passed; validator tested on genuine Office files and fuzzed (ADR 0003 G1 to G8); independent review; your written approval.
**To answer:** may the restricted-token launcher be built as product code, switched off until the acceptance above passes? Yes or no.

**Not part of this request:** approving the threat model.


## Owner decisions (2026-12-08)
D1 (test the firewall rules in an isolated Windows test VM), D2 (a dedicated, product-managed LibreOffice) and D3
(build the file and process isolation launcher; keep opening and macros off until their acceptance passes) were
**approved**. The approval authorises implementation and controlled testing. It waives no acceptance criterion, accepts
no residual risk and does not approve the threat model.

## Implementation of 2026-12-08
| Part | Where | State |
|---|---|---|
| Restricted launcher | `apps/backend/engine/isolation.py` | Used by the product for **headless** creation and generation. No unrestricted fallback: a failure fails the job |
| Visible editor window | `engine/editor.py` | **Not restricted yet** |
| Dedicated LibreOffice | `scripts/packaging/build_engine_pack.py`, `engine/Install-Engine.ps1`, `engine/detect.py` | Package built; installed and used from a test folder without administrator rights. Never installed in Program Files |
| Firewall rules for that copy | `IoaiEngineFirewall.ps1` (now includes nested programs: 32 programs, 64 rules) | **Never applied** |
| VM acceptance | `scripts/security/firewall/Test-EditorProtection.ps1` | Written, syntax-checked, **never run** |

What the launcher does: restricted token (restricting SIDs `Users`, `Everyone`, `Restricted`, logon session and one
random identifier per launch); only the job folder is granted to that identifier; `soffice.bin` is started directly in a
job object (memory limit, one process, UI restrictions) on a desktop of its own; the UNO client stays unrestricted with
a folder of its own; the profile template is made only by a separate run that creates a blank document.

Measured on the development machine (`tests/engine/test_isolation.py`, LibreOffice 26.8.3, synthetic files):
- TEST-EISO-01/02: Writer, Sheets and Slides are created, saved and reloaded; a macro in the restricted engine cannot
  read or write a user-private folder outside the job or start a program. The unrestricted control can do all three.
- TEST-EISO-03: each launch gets a new identifier and the other access entries are unchanged.
- TEST-EISO-04: the restricted process is not on the user's desktop and its input is not accepted.

A security review of this change found two high and four medium issues (engine on the user's desktop without UI limits;
engine-written profile files reaching the unrestricted editor; permission removal over a tree the engine controls; the
client's folder inside the engine's; overstated comments; no probe of `soffice.bin` itself in the VM kit). All six are
addressed in the code above.

### Remaining risks and untested items
- Files readable by `Users` or `Everyone` stay readable, including many folders on a second drive.
- The token does not restrict the network; that rests entirely on the unapplied firewall rules, and SMB, name lookups
  and loopback are outside program rules.
- Asking another program of the session to act (COM, WMI, task scheduler) has **no negative test**.
- Shared named objects of the logon session remain reachable. Kernel flaws are out of scope.
- A document produced by the restricted engine is later opened by the unrestricted editor, and the package check reads
  it in the backend process.
- Desktop and UI-limit behaviour, and the whole design, have run on one machine only.
- Linux and macOS: nothing designed or tested.

Gates: `OPENING_USER_FILES_ENABLED` and `ISOLATION_BOUNDARY_VERIFIED` remain **False**.

## Addendum 2026-12-09: the visible editor under the restricted token (D3) - NOT YET WORKING
What was built (code, tested): `ProcessGroup(keep_running=True)` (limits stay, no kill on close, so unsaved work survives
closing the application); `isolation.start_visible_editor` (restricted token, default desktop, no UI restrictions, job
memory limit and one-process limit, identifier granted on exactly the profile and the session's `working/` folder);
`editor.launch_restricted_editor` (opens only `session-<id>/working/<name>`, never falls back to an unrestricted
editor). Nothing calls it from the product yet.

Verified (`reports/d3-visible-editor-20261209.log`): TEST-VEIS-02 - with the same token and the same two grants, a probe
cannot read the original, the session manifest or another session's copy, cannot write beside the original or in the
session root, and can write in the working folder; the unrestricted control reaches all of them. TEST-VEIS-03 - a file
outside a session's `working/` is refused before anything starts.

**Blocker, measured:** LibreOffice's window (soffice.bin, not headless) stops at start with "The application cannot be
started. An internal error occurred." under (a) the restricted token, with and without the process limit, a seeded and an
unseeded profile, extra environment variables, and with extra restricting SIDs (Authenticated Users, Interactive, Local,
Administrators); and (b) a per-launch AppContainer with the product's capability. The same command starts when the
user's own SID is added as a restricting SID - which gives the process every user-only file and removes the boundary, so
it is **not** used. The instance pipe is not the cause (creating pipes with five descriptors succeeds under the token).
A probe under the token shows `SHGetFolderPath` is refused (E_ACCESSDENIED) for AppData, Local AppData, Documents and
Desktop; this is the leading hypothesis but is **not confirmed**: granting the token access to those folders would change
the user's own profile permissions and was not done. Not tried: a per-user fixed SID with attribute-only access on those
four folders (needs the owner's decision), redirecting the known folders, a different low-privilege launcher.

TEST-VEIS-01 (window appears, token restricted, editor outlives the launcher) is a strict expected failure naming this
blocker. The visible editor therefore still runs unrestricted, opened only on files the application made or on private
working copies, behind the network gate; `OPENING_USER_FILES_ENABLED` and `ISOLATION_BOUNDARY_VERIFIED` remain **False**.

## Addendum 2026-12-10: the visible editor under the restricted token WORKS (D3) - root cause found
**Result (executed, `tests/engine/test_editor_restricted.py`, 3 pass; screenshot of the real window checked by eye):** LibreOffice
Writer opens a private working copy under the restricted token on the user's desktop, with "Macros disabled" shown, its token is
restricted, and it is still running after the launcher released its job. TEST-VEIS-01 is no longer an expected failure.

**The 2026-12-09 hypothesis was wrong.** Shell known folders (AppData, Documents, Desktop) are refused under the token, but
that is not what stopped the window. Measured causes, in order found:
1. LibreOffice **lists the folder that holds its profile** before it starts. With only the profile folder granted it stops
   with "An internal error occurred" (default or private desktop, headless or not). The headless engine worked because it
   is granted the folder that *contains* its profile. List + traverse + read-attributes + synchronise + read-permissions on
   the parent, **not inherited**, is enough (`write` alone is not; `list` alone is). Entry: `PRODUCT_EDITOR_SID`, a fixed
   product identifier no account holds, carried only by the visible editor's token, on `profiles/` only.
2. LibreOffice ends its first start on a new profile with **exit code 81** and expects to be started again (also on the
   seeded profile). The headless engine restarted it; the visible launcher did not, so the window never appeared.
   `VisibleEditor` now restarts it (same rules, at most twice, watched for 20 s).

**Experiments that were NOT needed and were undone:** an attribute-only entry on AppData\Roaming, AppData\Local and three folders
below (approved by the owner); it fixed 7 of 9 shell-folder refusals and changed nothing about the start. It was removed; the
DACLs are back to the saved originals (`reports/d3-known-folder-acl-before-20261209.txt`, `...-after-revoke-20261209.txt`).
Documents and Desktop (inside OneDrive on the development computer) were never touched. No ACL on the user's profile remains
changed. A `Default` desktop / window-station entry was also tried in memory and was not needed.

**Boundary evidence (TEST-VEIS-02, same token, same grants, plus the new parent entry):** cannot read the original, the
session manifest, another session's copy or a sibling file in the profiles folder; cannot write beside the original, in the
session root or in the parent; can write in its working folder; the unrestricted control reaches all of them.

**Still not verified (NOT RUN / open):** interactive keyboard and mouse use (typing, formatting, tables, images, Hindi input),
save and reopen from the window, PDF export from the window, DOCX/XLSX/PPTX/ODF corpus in the window, behaviour when
closing, crash recovery in the window, network gates (D1) on a clean VM. `OPENING_USER_FILES_ENABLED` and
`ISOLATION_BOUNDARY_VERIFIED` remain **False** until those acceptance items pass.

## Addendum 2026-12-14: embedded content in the restricted editor (owner decision)

**Problem (B16).** `DisableActiveContent=true` stops LibreOffice from loading embedded objects, which includes its own
charts. In the restricted editor a chart could not be inserted, and a workbook that already had one **lost it on save**
(measured: `xl/charts/chart1.xml` present before, absent after). The same happened in an unrestricted LibreOffice with
the same profile, so the restricted token was not the cause.

**Decision (owner).** The restricted visible editor writes `DisableActiveContent=false`. Every other profile keeps `true`.

**What still protects.** The validator refuses OLE objects, ActiveX, embedded packages and DDE links before a file is
opened; link updates stay "never"; macro execution stays off; the editor keeps its restricted token, job and private copy.

**Residual risk.** Objects a person inserts or pastes themselves can now be activated. A validator gap would no longer be
backed by this setting. Neither gate (`OPENING_USER_FILES_ENABLED`, `ISOLATION_BOUNDARY_VERIFIED`) changes.
