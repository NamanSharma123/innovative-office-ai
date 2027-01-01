# ADR 0003: Secure opening of existing documents
Status: **Proposed. Layers 1 to 4 are partly implemented (validator, private copy, isolated check; `engine/validator.py`) and opening is still disabled.** Layers 5 and 6 (isolation, network control) are not implemented; see ADR 0004. 2026-12-02. Needs owner approval.

Opening existing documents and reopening them from Recent stays a **mandatory product requirement** (C-PHASES P1: native editor open/save, recent files). It stays disabled (`OPENING_USER_FILES_ENABLED = False`) until the gate at the end passes. A file the user selects is not thereby safe. A warning in the application is not one of the controls and cannot satisfy any gate item.

## Why LibreOffice settings are not enough
Measured on LibreOffice 26.8.3.1, Windows 11: a **linked video in a PPTX or ODP is requested under the shipped hardened profile**, in the visible editor and headless. The requester is Windows Media Foundation inside `soffice.bin`, which ignores LibreOffice's link settings and its proxy setting. Application settings are one layer, never the network boundary.

## Layers
All layers are required unless marked optional. Each fails closed: if a layer cannot run, the file is not opened.

### 1. Grant and private copy
- The path comes only from the OS picker or an OS open-file event; the UI sees an opaque ID (implemented, SR-07).
- Copy the file once, through one handle, into a new per-open private folder. Inspect and open **that copy**, so the bytes checked are the bytes parsed (closes the check-to-open race, R-F).
- The original is never modified in place. Saving back is an explicit, atomic action by the application that first confirms the original has not changed since the copy. Until that is designed and tested, the editor works on the copy and the user saves under a new name.

### 2. Validation before any LibreOffice process sees the file
A validator in a restricted worker (job object limits, time limit), standard library first. It inspects the container; it does not render.
- Allow-list by content **and** extension: DOCX, XLSX, PPTX, ODT, ODS, ODP. Everything else is refused, including legacy binary formats, HTML, RTF, CSV, flat XML ODF and templates, until each has its own inspection and fixtures.
- Limits (initial values, to be tuned with measured legitimate fixtures): file 100 MB; 5,000 entries; total expanded 500 MB; per entry 200 MB; compression ratio 200:1; XML nesting depth and attribute size bounded; no nested archive expansion.
- Entry names: no absolute paths, `..`, drive letters, duplicates or case-colliding names.
- XML: no DTD or entity declarations. A hardened parser is a new dependency decision (`defusedxml` is not installed) or a documented standard-library configuration with tests.
- Encrypted packages cannot be inspected: refuse.

### 3. Macros and active content
- Refuse macro-enabled types (`.docm`, `.xlsm`, `.pptm`) and any package with `vbaProject.bin`, ODF `Basic/` or `Scripts/` folders, script event bindings, ActiveX or OLE object parts.
- Keep the hardened profile (macros disabled). Product code never calls document scripts: the scripting API bypasses macro security.
- Refusal is the first release's behaviour. A sanitised copy (parts removed, user told what was removed) is a later, separately reviewed feature.

### 4. External references
Refuse, by structure and not by text search:
- OOXML: any relationship with `TargetMode="External"` other than a hyperlink; external workbook links; data connections and query tables; DDE and `WEBSERVICE`, `RTD`, `DDE` formulas; `INCLUDEPICTURE`, `INCLUDETEXT`, `LINK`, `DDEAUTO` fields; attached remote templates; **all linked audio and video**.
- ODF: any `xlink:href` that leaves the package (absolute URI, UNC, drive path, or relative path escaping the root) on anything other than a user-clicked hyperlink; `table:table-source`, `table:cell-range-source`, `office:dde-source`, `draw:plugin`, remote `draw:object` and `draw:image`; the formulas above.

A validator and LibreOffice may read the same file differently. So layer 4 reduces exposure; it does not replace layer 6.

### 5. Process and filesystem isolation
| Option | Network | Reads user files | Writes user files | State |
|---|---|---|---|---|
| Job object only (today) | open | yes | yes | in use |
| Low-integrity token + job | **open** | **yes** | mostly blocked | headless trial only (ADR 0002) |
| AppContainer / LPAC | blocked | blocked | blocked | LibreOffice stalls (ADR 0002) |
| Separate low-privilege account | needs firewall rule | blocked | blocked | needs administrator setup |
| Disposable VM (Windows Sandbox) | configurable | blocked | blocked | not on Windows Home; heavy |

No option tested so far gives network and read isolation with a working LibreOffice. The visible editor has no tested restriction at all.

### 6. Network
The control must sit outside LibreOffice and apply to `soffice.exe` and `soffice.bin` and anything they load.
- Candidate A: a Windows Filtering Platform / Defender Firewall outbound block for the engine's program paths, created by the installer (administrator once, never at daily use). It would also affect a user's own use of the same LibreOffice installation, so the product would need its own LibreOffice copy or the buyer's written agreement. Loopback is normally exempt from these rules, so loopback behaviour must be measured separately.
- Candidate B: AppContainer without network capability, if the stall can be solved.
- Candidate C: air-gapped deployment policy. This is a deployment condition, not a product control, and does not cover shared or connected machines.
- UNC and WebDAV references use Windows' own network client, possibly in other processes. They need their own test, because they can leak Windows credentials.

### 7. Recent
A recent entry grants nothing. Reopening runs layers 1 to 6 again from the beginning, including path validation. No stored "this file was checked" flag is trusted.

## Gate for turning opening on
| # | Requirement | Evidence |
|---|---|---|
| G1 | Validator with hostile, malformed, bomb and encrypted fixtures; fuzz and regression run | tests |
| G2 | Macro fixtures blocked in the visible editor, each with a control that ran | tests |
| G3 | Every external-content fixture refused by the validator **and**, with the validator bypassed, producing no traffic under the network control, each with a control | tests |
| G4 | Packet capture on a clean VM including child processes and system services: no external or UNC traffic | `docs/testing/external-content-capture.md` |
| G5 | Second-account test passed (R-071) | `docs/testing/cross-user/` |
| G6 | Owner's written decision on the remaining isolation gap (SR-10) after G1–G4 | threat model approval table |
| G7 | Security review of the implementation; no open Critical or High | review record |
| G8 | Normal-document fidelity: legitimate fixtures are not wrongly refused; refusal messages say why | tests |

SR-10 in V2-SEC requires native parsing to run in OS-appropriate restricted processes. A job object is not that, and a low-integrity token meets it only for writes. The owner cannot make a missing control exist by accepting it; G6 records which residual risk is accepted and for whom.

## Implementation status behind the gate (2026-12-22, branch feature/secure-reopen-multidoc)
`OPENING_USER_FILES_ENABLED` stays `False` (code constant in `engine/service.py`; nothing sets it True outside unit tests). While it is off, `POST /api/v1/editor/open/` answers 403 `opening_disabled` before any dialog, and the screen shows no Open button and Ctrl+O does nothing.

Built and unit-tested (real validator, real `WorkCopies`, fake editor session; `tests/engine/test_embed_open.py` TEST-EMB-70..82, `tests/engine/test_editor_dispatch_security.py` open tests, `apps/frontend` editor and documents tests):
- Native file dialog or a Recent number; the page never sends or sees a path.
- Layer 1 path grant (`validate_document_path`), layer 2 validation in an isolated process, private working copy with SHA-256, macro inventory (macro-bearing files and VBA smuggled into a DOCX are refused), one tab per file, admission by tab count and memory **before** anything is copied.
- Editor-side `open` command: plain file name inside the working folder only, three Office Open XML suffixes only, forced import filter, hidden, `MacroExecutionMode 0`, `UpdateDocMode 0`, one document per editor; refused for paths, UNC, URLs, device names, other suffixes.
- Save-back: external-change detection (hash of the original), the edited output is validated again before it may replace anything (`save_refused`), the original is never written in place by the editor; Save As writes elsewhere.
- Working copies of open documents stay on disk when the application shuts down, as recovery data.

Not yet done, and why the gate stays closed:
| Gate | Status | What it needs |
|---|---|---|
| G1 validator fixtures and fuzz | tests exist (`test_validator*.py`); mutation fuzz of the validator run 2026-12-29 (`testing/windows-final-acceptance.md`), not through the editor path | independent review of fixture coverage |
| G2 macro fixtures in the visible editor | NOT RUN with the real installed editor | installed-window run once opening may be enabled on a lab machine |
| G3 second half (validator bypassed, no traffic) | NOT RUN: needs the isolated lab | lab machine |
| G4 packet capture on a clean VM | NOT RUN: no lab available on this laptop (Windows 11 Home, no Hyper-V) | one authorised disposable Windows 11 machine; collaborator package |
| G5 second-account test (R-071) | NOT RUN | a second Windows account, independent tester |
| G6 owner decision on SR-10 | OPEN: the owner decides after G1-G4 evidence exists | owner |
| G7 security review | OPEN: no independent reviewer yet; the author's own review is not acceptance | independent reviewer |
| G8 fidelity of normal documents | NOT RUN for real DOCX/XLSX/PPTX through the installed editor | installed run once enabled |

Not implemented yet: external documents other than DOCX/XLSX/PPTX (ODF, legacy formats), a "file changed outside, keep mine / reload" dialog, a visible Save As for opened files in the UI beyond the existing button.

## Order of work (not started)
1. Validator and its fixtures (G1, G3 first half). No new dependency without approval.
2. Network control decision and prototype (G3 second half, G4). Needs approval: it requires administrator setup.
3. Private-copy open and save-back design.
4. Enable behind the unchanged constant only after G1–G8, in one reviewed commit.

## Not covered
A user can still open any file **inside** the LibreOffice window the application starts (R-G). No layer above applies to that path except a network control (layer 6) that binds the process itself.

## Additions from the internal security review (2026-12-02, finding M2; static review, not VAPT)
These tighten the layers above. They are requirements on the future implementation and are not implemented.
- **Force the file type.** Start the editor with an explicit input filter (`--infilter`) and, headless, a `FilterName`, chosen from the validated type. LibreOffice otherwise detects the format from content, so a file that is both a valid ZIP and RTF or HTML could pass the ZIP validator and be opened by another filter.
- **Formulas build references at run time.** `INDIRECT` and string-built references cannot be found by structure. Pin recalculation on load (`Calc/Formula/Load`, `OOXMLRecalcMode` and `ODFRecalcMode`) to "never" in the profile and test it. Layer 6 is the only real control for what a formula can construct.
- **Scan scope.** Inspect every XML part (also `styles.xml`, sub-documents of embedded objects, and VML `o:href` and `src`, which are not relationships). Refuse `w:altChunk` (HTML/MHT payloads carry their own URLs). Allow an external hyperlink relationship only when a hyperlink element refers to it, never when `r:link` or `r:embed` does.
- **DNS.** A program-path firewall rule does not stop name lookups made by the DNS Client service on behalf of `soffice.bin`, which can leak data. SMB goes through the kernel and WebDAV through WebClient. Gate G4 must test and name DNS, SMB and WebDAV separately.
- **Clicked links.** A user can click a UNC or `file:` hyperlink inside LibreOffice (NTLM leak, or opening an unchecked file, R-G). Needs its own gate item and test.
- **Version binding.** G3 and G4 evidence applies to one exact LibreOffice release (`TESTED_RELEASES`) and must be repeated whenever it changes.
- **Writer coverage.** Fixtures for Writer constructs beyond linked images (INCLUDEPICTURE, attached template, linked sections, frames, altChunk, OLE links) are required for G3. First fixtures exist in `tests/engine/link_fixtures.py`; not all have a working control (see the test results in `docs/progress.md`).
- **Concurrency.** Editor profile creation, launch and cleanup are serialised (review L1, fixed with a regression test). Opening from several threads must keep that property.
- **Job object caveat.** The WMI probe in ADR 0002 started a process outside the job object, so a job does not contain process lifetime for hostile content.

## Evidence on Mac (2027-01-01, development tests, one Apple M1 Mac, LibreOffice 26.8.3.1)
The gate stays closed and opening stays off. Test: `tests/native/test_mac_external_content.py`, on the packaged editor.
- **G3 first half:** the validator refused all 20 link fixtures.
- **G3 second half, partly:** with the validator bypassed, the editor in its macOS sandbox opened and drew all 20 and made no request. Linked video in PPTX and ODP did make a request in the control, which is the same editor source without its start-up sandbox check and with this computer's addresses open. So blocking is shown for these two only.
- **NO WORKING CONTROL for the other 18,** also with links allowed, a trusted folder, an open host list and the ordinary headless engine. Their silence proves nothing about the sandbox.
- **Linked files on the same Mac:** ten fixtures showed no content of a private file, but neither did the control, so this is NOT VERIFIED by fixtures. The start-up check of the editor does confirm that it cannot open a file beside its folder.
- **Still open on Mac:** G2, G4 (packet capture, DNS), G5, G6, G7, G8.
