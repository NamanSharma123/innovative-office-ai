# Threat model v0.8: approval brief
For the product owner. Full detail: `threat-model.md`. Prepared by the development assistant on 2026-12-02. **Not approved. The assistant cannot and does not approve it.** Reviews: author self-review and five static reviews by an internal AI agent; fixes made after the latest review are not re-reviewed. **No independent review, VAPT or certification exists.** Everything was tested on one Windows 11 machine with LibreOffice 26.8.3.1, using synthetic documents.

## 1. Where things stand
- Opening existing and recent files is **off** (a code constant). The application creates blank documents and opens only the one it has just made. This is a postponed mandatory feature; the design for turning it on is `docs/adr/0003-secure-document-opening.md`.
- **No operating-system sandbox exists.** A low-integrity trial was run and is **not adopted** (ADR 0002).
- P1-10 stays **open**. P1-11 has not been started.

## 2. Verified protections (measured; the evidence path is in brackets)
| Protection | What was shown |
|---|---|
| Spreadsheet and presentation links not fetched | With the shipped profile, a loopback test server saw **no request** for linked images, external workbook references, linked sheets, linked data ranges, WEBSERVICE formulas and linked objects in XLSX, ODS, PPTX, ODP, in the visible editor and the headless engine, **each with a permissive control that did fetch** [`reports/links-20261202/`] |
| Writer linked images | DOCX, ODT, HTML and a linked ODT section in the visible editor: no request, with controls [`reports/p110-validation/`, `reports/links-20261202/`] |
| Macros | On-open macros do not run in the product's visible editor; the control did run them |
| Pipes | Other accounts get read-only access according to the measured access lists. Two editor-pipe attacks were reproduced and fixed (per-launch profile) |
| Process control | Engine and job processes end on cancel, timeout and close; no leftovers found; limits on memory and process count are enforced [tests, `reports/low-integrity-20261202/`] |
| Opening user files | No API route reaches the editor with a user file (reviewer traced it) |
| Review fixes | J1, J2, J4–J7, J9–J11 hold (reviewer); L1 (race that could leave an unhardened profile) fixed with a test |
| Internal tooling | Cross-user scripts self-test passes; they cannot be altered or have their results forged by a third account without detection |

All network observations are requests to **one loopback HTTP server**. This is **not a packet capture**: DNS, UDP, other hosts, UNC/SMB and other processes were not observed.

## 3. Unverified protections (NOT RUN or unproven)
| Item | State |
|---|---|
| Other Windows accounts against the application, pipes, profiles, temp documents, token | **NOT RUN.** Procedure and scripts are ready (`docs/testing/cross-user-verification.md`); the self-test only shows the probe can detect access |
| DOCX INCLUDEPICTURE and attached remote template; ODT linked section in the headless engine | **Unproven**: the permissive control never fetched, so "no request" proves nothing |
| altChunk, frames, OLE links, UNC, WebDAV | Not tested |
| Offline behaviour of the whole product and of WebView2 | NOT RUN (`docs/testing/offline-clean-vm.md`) |
| Hand-typed document work, Hindi rendering, fidelity | NOT RUN (`docs/testing/manual-document-checklist.md`) |
| 4 GB machines, cold start, large documents, packaged build, non-Windows | NOT RUN |

## 4. Residual risks
Severity is the assistant's estimate.
| # | Risk | Severity | Note |
|---|---|---|---|
| 1 | **Linked video in PPTX/ODP is fetched from the network even with the hardened profile** (Windows Media Foundation, in `soffice.bin`; LibreOffice settings and proxy do not govern it) | **High if such a file is opened** | New. Reachable only by opening a file inside the LibreOffice window, while the application's own opening is off. Needs a control outside LibreOffice's settings |
| 2 | No sandbox: a LibreOffice flaw runs with the user's rights. Low integrity blocks ordinary writes and memory reads only; reads, network and same-user process kills remain | High if a flaw exists | Keep "no automatic parsing" and opening off |
| 3 | LibreOffice crashed intermittently on synthetic files (about 1 in 18 low-integrity runs; 5 headless link runs) | Medium | Not investigated |
| 4 | Inside LibreOffice the user can open any file or URL; editor is unrestricted and detached | Medium | Document in the alpha guide; decide at packaging |
| 5 | A job object does not contain a process started through WMI | Low-Medium | Seen at normal integrity |
| 6 | Crash recovery data is deleted at the next launch | Low (data loss) | Review L2 |
| 7 | Windows file dialog can connect to a typed address | Low | P1-14 capture |
| 8 | Local program can stall the application or an engine job | Low | Accept |
| 9 | File swapped just before LibreOffice opens it | Low | Private copy before opening user files (ADR 0003) |
| 10 | Same-user programs and administrators | Out of scope | State in documentation |
| 11 | Desktop shell relies on pywebview 6.2.1 internals | Medium on upgrade | Pin and rerun |
| 12 | Developer options `--data-dir`, `--ui-dir` | Low | Remove from the package |
| 13 | LibreOffice checked by version and folder permissions, not signature | Low | Packaging |
| 14 | Profile per launch: preferences reset, "Document in use" after a crash, slower open | Usability | See section 7 |

## 5. Required external testing (your team)
| Test | Why it cannot be done here | Package |
|---|---|---|
| Second standard Windows account | Two accounts and an administrator, on a test machine; this environment must not create accounts or change permissions | `docs/testing/cross-user-verification.md`, `scripts/security/cross_user/` |
| Network capture of the external-content fixtures on an isolated VM | Needs packet capture of DNS, UDP, SMB and other processes, an isolated network and a canary host | `docs/testing/external-content-capture.md`, `scripts/security/external_content/` |
| Offline clean-VM proof of the whole product | Clean image, offline installer (P1-14) | `docs/testing/offline-clean-vm.md` |
| Manual document functionality | A person typing and viewing | `docs/testing/manual-document-checklist.md` |

## 6. Phase 1 blockers (P1-10 stays open until these pass or you formally decide otherwise)
1. Cross-user test passed (R-071).
2. Remote-content blocking proven for the required formats **and** the linked-video finding resolved or formally accepted with the exposure stated; Writer cases with no control resolved.
3. Opening existing documents and Recent: implemented securely and verified. Phase 1 requires it (C-PHASES P1). The design and its gate G1–G8 are in ADR 0003; none is implemented.
4. Offline clean-VM evidence (P1-14).
5. Threat model reviewed and decided by you (and an independent review for R-101).
6. Normal Phase 1 gate items: benchmarks, SAST/SCA/SBOM scans (P1-12, P1-13), and the open P1-02 owner review.

## 7. Commercial release blockers (beyond Phase 1)
Isolation for hostile files and a network control that holds for linked media (SR-10); independent VAPT or source review and retest (V2-AUDIT); signed installer, signing keys, SBOM, hash manifests and anti-downgrade; removal of developer options and tools from the package; signature checks for LibreOffice and WebView2; Linux and macOS verification if sold there; accessibility and screen-reader checks; 4 GB and cold-start performance (the 4 s open target was met in one session and missed in another; the new-profile cost is the main contributor, see `docs/benchmarks/baseline.md`); crash-recovery design; RITES/GeM and buyer requirements, which are not claimed.

## 8. Decisions needed from you
1. Accept the scope exclusions (risk 10).
2. Accept the native token design and the pinned-library dependency (risk 11).
3. Low-integrity engine: the trial is complete and shows partial protection only. Adopt, extend or drop? It does not meet SR-10 alone.
4. Linked video (risk 1): which control to pursue: a firewall rule on the engine's programs (administrator setup at install), AppContainer work, or a validator that refuses linked media. A validator alone is not sufficient (ADR 0003).
5. Conditions for turning opening back on (suggested: ADR 0003 gate G1–G8).
6. Accept the editor trade-off (risk 14) and the crash-recovery loss (risk 6).
7. Accept risks 7, 8 and 9.

## How to respond
Fill in the **Owner approval** table at the end of `threat-model.md` (decision, name and role, date, commit, conditions). The assistant will not fill it in. Approval does not close any item in sections 3, 5 or 6.
