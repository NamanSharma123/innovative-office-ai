# Scope addendum 001: macro support
Version 1.0, 2026-12-02. Authorised by the product owner (Innovative AI Solutions) in the session instruction of 2026-12-02. **This addendum adds a requirement. It does not edit or weaken `docs/specs/PRODUCT-CONTRACT.md`**, whose v2 offline and security requirements keep controlling every phase (SHA-256 `4592dfac…f8ea` is unchanged). Where this addendum and the contract could conflict, the stricter rule applies.

## 1. Requirement
Macros are a **supported office productivity feature**, not permanently unavailable. The product must, in stages and only where the stated security boundary exists:
1. Preserve macros in documents it opens and saves (never silently remove or alter them).
2. Let the user create, record where supported, edit and manage LibreOffice Basic macros (Macro Manager, native Basic IDE).
3. Run macros manually, and on document events only under an explicit policy.
4. Support, with measured and documented limits, VBA in macro-enabled XLSM, DOCM and PPTM, and macros in ODF documents.
5. Support digitally signed macros, trusted publishers and administrator-managed policy.
6. Support controlled Python scripting where technically appropriate.

The technology stack in the contract is unchanged (LibreOffice/UNO, no editor from scratch). **No claim of full Microsoft VBA compatibility is made or permitted.**

## 2. Security baseline (unchanged, and stricter than before)
1. **Macros stay disabled by default.** Unknown macros are disabled. Unrestricted automatic execution is never offered.
2. **A user's approval and a trusted signature never replace** process isolation, filesystem restriction or network enforcement.
3. **Execution gate.** Macro execution in a customer environment is allowed only when all of these are verified on that machine and recorded as evidence: (a) network enforcement for LibreOffice is installed and effective (ADR 0004, proven by capture); (b) a filesystem and process boundary exists that stops a macro from reading or writing outside the document-access grants and from starting unrestricted programs (ADR 0005, **not available today**); (c) the policy mode permits it. Until then execution is **disabled**, and the Macro Security Center shows that and why.
4. Macros must not bypass document access grants, start unrestricted external programs, read confidential files without authorisation, or cause external runtime network traffic.
5. **No macro execution** in unattended conversion, OCR, indexing, batch or other background processing, unless a separate execution policy is authorised and verified.
6. The unrestricted scripting interface (which bypasses macro security) is never used to run document scripts. Product code must not call document scripts (existing rule).
7. LibreOffice's security level is never lowered globally, and independently installed LibreOffice configurations are never modified. The product uses its own per-launch profile.
8. Experimental execution is confined to controlled isolated test machines with synthetic files (`tests/` and `scripts/experiments/`, never shipped).

## 3. Policy modes (Macro Security Center)
| Mode | Meaning | Availability |
|---|---|---|
| Disable all macros | Nothing runs. Macros in documents are preserved and inventoried, never executed | **Implemented, default, only selectable mode today** |
| Per-document or per-session approval | The user approves a named document for this session, after the execution gate is met | Not available until the gate is met (shown as unavailable, with the reason) |
| Verified signed macros only | Runs only macros whose signature verifies against a trusted publisher | Not available until the gate and signature handling are met |
| Administrator-managed policy | An administrator-supplied, signed policy file constrains modes, publishers and documents | Not available; design only |

## 4. Document handling
- Macro-bearing formats (DOCM, XLSM, PPTM, ODF with Basic) are **recognised, not indiscriminately rejected**. The validator reports them as macro-bearing, with an inventory (parts, sizes, hashes, signature part present or not). A malformed or unsupported package is still refused.
- A macro-bearing document opens in a working copy with macros disabled. **Save back is allowed only if the macro parts of the edited copy are byte-identical to the original's**; otherwise the user is told why and offered Save As. Macros are never silently dropped.
- Macro parts are never opened, parsed beyond their container structure, or executed by the application.

## 5. Compatibility statement (to be measured, not asserted)
Documented in `docs/testing/macro-compatibility.md` from reproducible synthetic fixtures: supported VBA constructs, unsupported objects and methods, ActiveX, COM automation, Windows API declarations, platform differences, and signature behaviour. Unmeasured items are marked NOT RUN.

## 6. Status of each capability (kept current in `docs/progress.md`)
| Capability | Status 2026-12-02 |
|---|---|
| Preserve macros (inventory, byte-identical save-back guard) | In progress |
| Macro Security Center (policy display, mode "disabled") | In progress |
| Macro Manager (inventory of macros in a document, read-only) | In progress |
| Create, record, edit, manual run, Basic IDE | **Not started: needs the execution gate** (experimental only on an isolated machine) |
| VBA compatibility, XLSM/DOCM/PPTM round trips | Measured in part (see compatibility document) |
| Signed macros, trusted publishers, enterprise policy | Not started |
| Python scripting | Not started |

## 7. Approvals required
Before execution is enabled for customers: the isolation boundary (ADR 0005) needs owner approval for any significant architecture change, dependency or LibreOffice modification; the execution gate evidence must exist; the threat model must be approved by the owner and independently reviewed.
