# QA report: Innovative Office AI internal testing
Copy this file for each tester and test run. Use only **PASS**, **FAIL** or **NOT RUN** in result cells. A cell may not be PASS if its positive control did not pass, if the item was skipped, or if evidence is missing.

| Field | Value |
|---|---|
| Tester (name, role) | |
| Date (UTC) | |
| Source commit (`git rev-parse --short HEAD`) | |
| Machine (VM or physical, Windows build, RAM) | |
| LibreOffice version (must be 26.8.3) | |
| Network (isolated switch, canary name and address) | |
| Evidence folder and its SHA-256 list | |

## A. Automated (run by development; copy these as received, do not edit)
Rerun by the team only for comparison. Results must be reported as received: skipped = NOT RUN, expected failure = FAIL (known) or NOT RUN (no control).

| Check | Command | Result | Counts | Evidence |
|---|---|---|---|---|
| Lint, types, frontend lint, Vitest, build, pytest, secret pattern scan | `scripts\check.ps1` | | passed / failed / skipped / expected failures | `reports\checks\<time>\` |
| Document validator (62+ tests) | `pytest tests\engine\test_validator.py` | | | |
| Network-protection check and gate | `pytest tests\engine\test_netguard.py` | | | |
| External content with controls | `pytest tests\engine\test_external_content.py -rxXs` | | known-unblocked: 4; no-control: see register | |
| Crash recovery preservation | `pytest tests\security\test_crash_recovery.py` | | stand-in files, not LibreOffice-written | |
| Working copies, save-back, recovery of saved edits with the real LibreOffice | `pytest tests\engine\test_workcopy.py tests\engine\test_workcopy_real.py` | | | |
| Macro classification, round trips, boundary and VBA-style measurements | `pytest tests\engine\test_validator_macros.py tests\engine\test_macro_roundtrip.py tests\engine\test_macro_compat.py` | | | |
| Validator corpus and fuzzing (false refusals, injections) | `pytest tests\engine\test_validator_corpus.py` | | | |

## B. Manual (your team)
| ID | Test | Expected | Result | Evidence | Notes |
|---|---|---|---|---|---|
| T5-A | Writer: type, format, table, save, reopen, Hindi, close | per checklist section A | | | |
| T5-B | Calc: data, formulas, save, reopen | per checklist section B | | | |
| T5-C | Impress: slides, slideshow, save, reopen | per checklist section C | | | |
| T5-D | Fidelity, Hindi/Unicode, fonts, right-to-left | per checklist section D | | | |
| T5-E | Shutdown and cleanup (no leftover `soffice`/`python`/WebView processes) | per checklist section E | | | |

## C. External (your team, test hardware)
| ID | Test | Control result (required first) | Protected result | Overall | Evidence | Notes |
|---|---|---|---|---|---|---|
| T1 | Cross-user: second standard account | self-test `SELF-TEST OK` | `CROSS-USER RESULT:` | | | |
| T2 | Packet capture, 20 fixtures | permissive run showed traffic: yes / no / which | hardened run: requests seen: list | | | |
| T3 | Linked video (PPTX, ODP) | baseline `NSPlayer/WMFSDK` seen without rules: yes / no | with rules: none seen: yes / no | | | |
| T4a | Firewall install, scope and exit codes | | | | | |
| T4b | Protected runs (guide section 5 rows 1-12) | | rows 1, 2, 4, 5, 6: none seen; rows 10, 11 work | | | |
| T4c | Fail-safe checks (guide section 6) | | each refuses | | | |
| T4d | Upgrade, repair, uninstall, OEM clone (guide section 7) | | | | | |
| T6 | Offline clean VM, whole product | | zero external connections | | | |
| T8 | Working copies, save-back, recovery (checklist G) | | | | | not runnable until opening is enabled |
| T9 | Macro documents, Macro Security Center (checklist H) | | | | | |
| T10 | Isolation experiment (restricted token, brokered UNO, boundary macros) | control allowed outside access: yes / no | restricted denied: yes / no; spawn and COM recorded | | | |
| T11 | Network protection deployment: install, upgrade, rollback, OEM clone, uninstall | | | | | |

### Recorded, not pass or fail (owner decisions)
| Item | Observed |
|---|---|
| DNS queries for the canary name: sent by which process | |
| SMB / NTLM traffic for a UNC link | |
| WebDAV traffic | |
| Loopback behaviour | |

## D. Findings
| # | Severity guess | Description | Steps and evidence | Security related |
|---|---|---|---|---|

## E. Sign-off
Tester: ________________  Date: ________  Reviewed by (owner): ________________  Date: ________
This report does not approve the threat model, close P1-10, or certify the product. It is not VAPT.
