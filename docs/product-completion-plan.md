# Product completion plan
Updated 2026-12-03. Companion to `tasks.md` (Phase 1 task states) and `inspection/traceability.md` (evidence).
This plan schedules work. It changes no requirement and no acceptance gate in `specs/PRODUCT-CONTRACT.md` or ADDENDUM-001.

States: **READY** (can start now), **IN PROGRESS**, **BLOCKED** (cannot proceed), **IMPLEMENTED** (code and tests exist, gate not met), **VERIFIED** (gate met with evidence), **RELEASE BLOCKED** (works in a controlled setting, must stay restricted).

## Sequencing authorisation
2026-12-03, owner: independent P1-11, P1-12, P1-13 and P1-14 work may proceed while P1-10's external verification is open. Dependent features stay restricted in normal operation until their security prerequisites pass. P1-10 and P1-15 are not complete and Phase 1 is OPEN. This covers Phase 1 task order only; it does not authorise starting Phases 2-6 (see the proposals below).

## Phase 1
| ID | Requirement | Status | Depends / security prerequisite | Acceptance and tests | External resource | Pri | Next action |
|---|---|---|---|---|---|---|---|
| P1-01..09 | Foundation | VERIFIED on Windows (P1-02 owner review open) | R-101 | As traceability | Owner review | 2 | Owner reviews threat model |
| P1-10 network | No external traffic, children included | BLOCKED | Firewall rules applied and captured | R-112; linked video must stop | **Test VM** | 1 | Run `testing/firewall-network-isolation.md` on a VM |
| P1-10 other users | Cross-account protection | BLOCKED | - | R-071 | **Second Windows account** | 1 | `testing/cross-user-verification.md` |
| P1-10 isolation | Process and filesystem boundary | BLOCKED (decision) | ADR 0005 | Probes repeated on a VM, including macro process spawn and GUI | **Owner decision, VM** | 1 | Decide ADR 0005; probe D:\ and Users-readable folders (open limit) |
| P1-10 opening/saving | Working copies, conflicts, save-back, recovery | RELEASE BLOCKED | Network, isolation, validator corpus | Existing workcopy tests; manual checklist | Team, genuine Office files | 1 | Collect genuine Office files; end-to-end crash recovery |
| P1-10 validator | Hostile documents | IMPLEMENTED | Review of fixes | Corpus, fuzzing | Office-made corpus | 2 | Re-review fixes (R-117) |
| P1-11 | One real DOCX generation, atomic output | IMPLEMENTED, RELEASE BLOCKED (needs network protection like every creation) | P1-10 network | TEST-GEN-01..07 PASS; opened and reloaded by real LibreOffice; **visible editor check by a person NOT RUN** | VM | 1 | Verify on the VM with rules installed |
| P1-12 | Benchmarks, startup, RSS, overhead | IN PROGRESS | - | `benchmarks/baseline.md`; budgets partly missed | Reference and 4 GB machines | 2 | Speed up the firewall query (needs installed rules to prove equivalence); editor profile cost; Locust (needs approval) |
| P1-12 lab monitoring | Prometheus/Grafana | IN PROGRESS | Review of a lab scrape credential | Live scrape | Prometheus, Grafana (approval) | 4 | Lab runner (`observability/README.md`) |
| P1-13 | SAST, SCA, secrets, SBOM, local API scan | IN PROGRESS | - | R-090 | **Approval to install** `requirements/security.lock`; working DNS for SCA; ZAP and Gitleaks not pinned | 1 | Approve security tools |
| P1-14 package | Installable internal alpha | IMPLEMENTED (unsigned) | - | Build, `--check`, install and uninstall on this machine | - | 2 | See progress for the measured result |
| P1-14 offline proof | Clean-VM install and capture | BLOCKED | Firewall rules | R-100 | **Clean VM** | 1 | `testing/offline-clean-vm.md` with the alpha package |
| P1-15 | Gate audit, release notes | BLOCKED | P1-10..14 | Every gate PASS, FAIL or NOT RUN | All of the above | - | - |

## Usable-office items requested 2026-12-03
| Item | State today | Next action |
|---|---|---|
| Create documents (Writer, Sheets, Slides) | IMPLEMENTED, RELEASE BLOCKED | VM verification |
| New document from text | IMPLEMENTED, RELEASE BLOCKED | Same |
| Edit and save | In LibreOffice's window; RELEASE BLOCKED | Manual checklist |
| Save As, save-back, file conflicts, recovery screen | IMPLEMENTED for working copies, RELEASE BLOCKED (opening is off) | Isolation and validator gates |
| Recent files | List IMPLEMENTED; reopening RELEASE BLOCKED | Same |
| Document templates | Not implemented (P2: letter, report, invoice, quotation come with P4 template generation) | Sequencing proposal S1 |
| Settings | Theme, diagnostics (with low-disk warning), macro security view IMPLEMENTED | Persist theme; storage location display |
| Error messages | IMPLEMENTED for existing flows | - |
| File associations, Open With, product window icon | Not implemented; icon is in the alpha package | P6 / signed installer |

## Macros (ADDENDUM-001)
Inventory, preservation, classification and the Security Center and Manager views: IMPLEMENTED (display only). Editing, recording, execution, signatures, trusted publishers, administrator policy: BLOCKED on a verified isolation boundary and network enforcement. Execution remains impossible to enable.

## Storage management
| Item | State |
|---|---|
| Configurable data location (`IOAI_DATA_DIR`), development root on D: | IMPLEMENTED, TEST-STO-01..09 PASS |
| Temporary, job, profile cleanup; bounded logs and recovery data | Existing |
| Development cleanup with preview and age limit | IMPLEMENTED |
| Low-disk warning | IMPLEMENTED in Settings > Diagnostics only |
| Configurable quotas and retention in the product; in-app cleanup preview; refusing work when disk is full | READY |
| Residual: ownership of the configured folder's parent is not checked (review M2) | Open |
| `--data-dir` option skips the configured-folder checks (review L3) | Open |

## Later phases: ready modules and proposed order (each needs approval)
The contract allows the next phase only when the previous gates pass. Nothing below is started.
| ID | Proposal | Why it is independent | Needs |
|---|---|---|---|
| S1 | P2 text templates (letter, report) on top of the P1-11 generator | Writes new files from user text only | Approval to start P2 work early |
| S2 | P2 PDF merge, split, extract images | New output files; **parses untrusted PDFs**, so it must run in the limited worker and stays restricted until isolation passes | S1-style approval; pypdf, pypdfium2, Pillow license and version review |
| S3 | P3 OCR prototype, English and Hindi | Separate worker | Tesseract data licenses; accuracy fixtures |
| - | P4 translation, voice, AI, RAG | Models, runtimes, licenses | Not proposed yet |
| - | P5 licensing, encryption, updates | Security-critical | Architecture decisions and key custody |
| - | P6 signed installers, OEM, Linux, macOS | Certificates, native machines | Purchases and hardware |
