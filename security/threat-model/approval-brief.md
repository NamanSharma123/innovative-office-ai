# Threat model v0.9: approval brief
For the product owner. Full detail: `threat-model.md`. Prepared by the development assistant on 2026-12-02. **Not approved. The assistant cannot and does not approve it.** Reviews: author self-review and six static reviews by an internal AI agent; **the fixes made after the latest review (review 3) are not re-reviewed.** **No independent review, VAPT or certification exists.** Everything was tested on one Windows 11 machine with LibreOffice 26.8.3.1, using synthetic documents.

## 1. Where things stand
- Opening existing and recent files is **off** (a code constant) and stays off until the ADR 0003 gate passes. It remains a mandatory product requirement.
- Your decisions of 2026-12-02 are recorded: external runtime traffic is **not** accepted; enforceable network isolation is being pursued; the low-integrity engine is **not** the boundary; document validation is an additional layer only.
- Added this round: a structural **document validator** (run in a limited process), a read-only **network-protection check** that also gates opening, a **firewall installer (prepared, NOT applied anywhere)**, forced input filters, crash-recovery preservation, and the QA package for your team.
- **No operating-system sandbox exists, and no network enforcement is installed.** P1-10 stays **open**; P1-11 has not been started.

## 2. Verified protections (measured; evidence paths in brackets)
| Protection | What was shown |
|---|---|
| Spreadsheet and presentation links not fetched | With the shipped profile a loopback test server saw no request for linked images, external workbook references, linked sheets and ranges, WEBSERVICE and linked objects in XLSX, ODS, PPTX, ODP, in the visible editor and the headless engine, each with a permissive control that did fetch [`reports/links-20261202/`] |
| Writer linked images and sections | DOCX, ODT, HTML images and linked ODT sections (also headless, with an explicit update control): no request, with controls |
| Macros | On-open macros do not run in the product's visible editor; the control did run them |
| Validator (one layer) | Refuses all 20 external-content fixtures, macros, embedded objects, encryption, DTDs, bombs, polyglots and unsafe ZIP layouts; accepts minimal and real LibreOffice-written documents; bypass attempts from the internal review are tests [`tests/engine/test_validator*.py`] |
| Forced format | The real LibreOffice honours `--infilter`, and a wrong filter does not open the file [`tests/engine/test_input_filter.py`] |
| Fail-safe gate | Opening user files requires verified network protection **and** an accepted document; every failure to find out is "unknown", never "protected" (synthetic data) |
| Pipes | Other accounts get read-only access according to the measured access lists; two editor-pipe attacks were reproduced and fixed |
| Process control | Engine and job processes end on cancel, timeout and close; no leftovers found |
| Review fixes | J1-J11, L1 (profile race), L3, L4 and review 3's H1-H5, M1, M3, M4, L2, L3 are fixed with tests; none re-reviewed |

All network observations are requests to **one loopback HTTP server**. This is **not a packet capture**: DNS, UDP, other hosts, UNC/SMB and other processes were not observed.

## 3. Failed protections (measured failures)
| Item | Result |
|---|---|
| **Linked video in PPTX and ODP** | **FAIL.** Requested over the network even with the hardened profile, in both the visible editor and the headless engine. The requester is `soffice.bin` itself (Windows Media Foundation inside the process). LibreOffice settings and proxy do not stop it. Only an outside control can [`reports/video-20261202/`] |
| AppContainer isolation of LibreOffice | **FAIL (blocked).** LibreOffice cannot create its hard-coded global pipes inside an AppContainer (error 5; `LOCAL\` pipes work) and idles. Not fixable without changing LibreOffice or weakening Windows protections |
| Low-integrity engine as a boundary | **Does not meet SR-10.** Blocks writes, registry writes and memory reads only; reads, network and same-user process kills remain. Not adopted |
| Loopback tests as firewall evidence | **Cannot work.** Windows Firewall does not filter loopback, so the repository's own tests can never show the firewall blocking anything. Only the VM capture can |

## 4. Unverified protections (NOT RUN or unproven)
| Item | State |
|---|---|
| Firewall rules actually blocking LibreOffice (including linked video) | **NOT RUN.** Installer and guide ready; needs your approval and a test VM |
| The product's status check against real installed rules | Never run against rules: the filter-reading part ran against zero rules only |
| Other Windows accounts against the application | **NOT RUN.** Guide and scripts ready |
| Six Writer constructs (INCLUDEPICTURE, INCLUDETEXT, VML link, altChunk, frame, attached template) | **Not demonstrable:** LibreOffice 26.8.3 makes no request even with protections off, so no control exists. Recorded as NOT VERIFIED (12 expected failures, 12 skips), never as passes. The validator refuses all six |
| DNS, SMB/UNC, WebDAV, WPAD behaviour | Not tested; likely gaps of program rules |
| Validator fuzzing, and legitimate Word/Excel/PowerPoint-made documents | NOT RUN (false-rejection rate unknown) |
| End-to-end crash recovery | Preservation tested with stand-in files; LibreOffice-written recovery data could not be produced; no restore path |
| Offline behaviour of the whole product and WebView2 | NOT RUN |
| Hand-typed document work, Hindi rendering, fidelity | NOT RUN |
| 4 GB machines, cold start, large documents, packaged build, non-Windows | NOT RUN |

## 5. Residual risks
Severity is the assistant's estimate.
| # | Risk | Severity | Note |
|---|---|---|---|
| 1 | Linked video fetched (above) | **High if such a file is opened** | Reachable only inside the LibreOffice window while the application's opening is off. Control: firewall rules (ADR 0004), validator, gate |
| 2 | No sandbox: a LibreOffice flaw runs with the user's rights | High if a flaw exists | AppContainer blocked; low integrity partial and not adopted |
| 3 | Firewall rules do not cover SMB, the DNS Client service's lookups or loopback; path-based; need administrator once; Group Policy can override | Medium | ADR 0004 gaps table. SMB and DNS need the capture to decide |
| 4 | The validator is one layer, default-deny, unfuzzed, may refuse legitimate files, and may differ from LibreOffice's reading in unmeasured ways | Medium | New |
| 5 | Editor opens the original after a hash check, not a validated copy | Low-Medium | Needs your decision on save semantics (review M2) |
| 6 | LibreOffice crashed intermittently on synthetic files | Medium | Not investigated |
| 7 | Inside LibreOffice the user can open any file or URL; editor unrestricted and detached | Medium | Network rules would cover URLs; files not |
| 8 | A job object does not contain a process started through WMI | Low-Medium | Seen at normal integrity |
| 9 | Crash recovery: preserved but not restorable; no notice | Low-Medium (data loss) | New wording |
| 10 | Windows file dialog can connect to a typed address | Low | P1-14 capture |
| 11 | Local program can stall the application or an engine job | Low | Accept |
| 12 | Programs of the same user, and administrators | Out of scope | State in documentation |
| 13 | Desktop shell relies on pywebview 6.2.1 internals | Medium on upgrade | Pin and rerun |
| 14 | Developer options `--data-dir`, `--ui-dir`; developer scripts present | Low | Remove from the package |
| 15 | LibreOffice checked by version and folder permissions, not signature | Low | Packaging |
| 16 | Profile per launch: preferences reset, "Document in use" after a crash, slower open | Usability | New measurements in `docs/benchmarks/baseline.md` |

## 6. Required external testing (your technical team)
| Test | Why it cannot be done here | Package |
|---|---|---|
| Firewall install, scope, protected runs, fail-safe and removal on an isolated VM | System-level change: **needs your approval**, administrator, a VM and canary host | `docs/testing/firewall-network-isolation.md`, `scripts/security/firewall/` |
| Packet capture of the 20 fixtures | Capture of DNS, UDP, SMB and other processes; isolated network | `docs/testing/external-content-capture.md`, `scripts/security/external_content/` |
| Second standard Windows account | Two accounts and an administrator; this environment must not create accounts | `docs/testing/cross-user-verification.md`, `scripts/security/cross_user/` |
| Offline clean-VM proof of the whole product | Clean image and the P1-14 installer | `docs/testing/offline-clean-vm.md` |
| Manual document functionality | A person typing and viewing | `docs/testing/manual-document-checklist.md` |
| Everything above in one package with a report template | | `docs/qa/INTERNAL-QA-PACKAGE.md`, `docs/qa/REPORT-TEMPLATE.md`, built by `scripts/qa/build_package.py` (local only) |

## 7. Phase 1 blockers (P1-10 stays open until these pass or you formally decide otherwise)
1. Network enforcement installed and proven by capture, including the linked video and the SMB and DNS gaps decided from evidence.
2. Cross-user test passed (R-071).
3. Opening existing documents and Recent implemented **and** verified: validator fuzzed and tested on real Office files, the editor and network layers in place, gate G1-G8 of ADR 0003 passed.
4. Remote-content protection resolved for the required formats (the Writer constructs with no control are recorded, not passed).
5. Offline clean-VM evidence (P1-14).
6. Review of the post-review fixes, and your decision on the threat model (an independent review is still required for R-101).
7. Normal Phase 1 gate items: benchmarks, SAST/SCA/SBOM (P1-12, P1-13), the open P1-02 owner review.

## 8. Commercial release blockers (beyond Phase 1)
A restricted-process boundary for hostile files (SR-10) that works with LibreOffice; independent VAPT or source review and retest (V2-AUDIT); signed installer with the firewall step, signing keys, SBOM, hash manifests, anti-downgrade; removal of developer options and tools from the package; signature checks for LibreOffice and WebView2; Linux and macOS isolation designs and native tests if sold there; accessibility and screen readers; 4 GB and cold-start performance (the profile-per-launch cost is the main contributor to the open-time rise, see the baseline); a restorable crash-recovery design; RITES/GeM and buyer requirements, which are not claimed.

## 9. Decisions needed from you
1. **Approve installing the firewall rules on a test VM** (system-level change), or direct otherwise.
2. Whether creating a blank document should also be gated on network protection (currently it is not, because it opens no external content).
3. Save semantics for opened documents: keep opening the original after a hash check (current), or open a private copy and design save-back (closes the start-up window, changes what Save does).
4. Accept or reject the validator's default-deny refusals (charts and objects in ODF, unlisted part types) until a legitimate-document corpus measures them.
5. The conditions for turning opening on: suggested ADR 0003 gate G1-G8 plus items 1 to 3 above.
6. Accept the other residuals in section 5 (items 8, 10, 11, 14, 16).

## How to respond
Fill in the **Owner approval** table at the end of `threat-model.md` (decision, name and role, date, commit, conditions). The assistant will not fill it in. Approval does not close any item in sections 3, 4, 6 or 7.

## 2026-12-02 update (v0.10)
- Added since the last brief: private working copies with explicit save-back, the network gate on every launch (including creation), macro handling under ADDENDUM-001 (**nothing executes**), the recovery and macro screens, and review 4 (`reviews/2026-12-02c-p1-10-internal-review-4.md`).
- **Verified:** save-back, conflict and recovery of saved edits with the real LibreOffice; macros are classified, preserved for ODF Basic, and cannot be enabled; validator measured on 21 documents.
- **Failed:** no macro isolation boundary in the product; the restricted-token experiment covers file effects only for user-only ACLs, not the network. Last full check: pytest 1 failure (timing, see the skip register).
- **Unverified (NOT RUN):** installed firewall rules and capture, VBA preservation, GUI under restriction, recovery of unsaved typed text, real-window UI review.
- **Residual risks:** same-user malware; SMB and DNS; VBA import parsing (NEW-9); backup lifecycle (NEW-5); open Low items.
- **Phase 1 blockers:** the items above plus your decisions listed in `docs/progress.md`. **Commercial blockers:** VAPT, RITES, GeM, Microsoft compatibility: none done, none claimed.
- This brief does not approve the threat model; that decision is yours.
