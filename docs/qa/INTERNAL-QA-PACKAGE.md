# Internal QA testing package (P1-10 security validation)
Audience: Innovative AI Solutions technical team and testers. **Internal testing only. Not a release, not commercially ready.** Nothing in this package has been published, uploaded or sent by the development assistant; building it creates a local folder and zip only (`python scripts/qa/build_package.py`).

Do not run anything with an elevated or account-changing step on the owner's development machine. Use test machines or VMs that hold no real documents.

## 1. How to read the results
Results are kept in three separate groups. **Do not merge them.**
| Group | Who ran it | Status in this package |
|---|---|---|
| **A. Automated** (pytest, Vitest, lint, types) | development, on the owner's development machine | **Already run.** Numbers are in section 3 and `docs/progress.md`. Your team may rerun them; results are only a PASS where a positive control also passed |
| **B. Manual** (a person at a keyboard) | your team | **NOT RUN** |
| **C. External** (second account, packet capture, clean VM, firewall install) | your team, on test hardware | **NOT RUN** |

A skipped, expected-failure or unrun item is **never** reported as a pass. `docs/testing/skip-xfail-register.md` explains every skip and expected failure.

## 2. What the team must do
| # | Test | Group | Guide | Needs | Expected result | Evidence |
|---|---|---|---|---|---|---|
| T1 | Cross-user verification (second Windows account) | C | `docs/testing/cross-user-verification.md` | two standard accounts, test machine, administrator for account creation only | `CROSS-USER RESULT: PASS` | `reports\cross-user\<time>-second-user\` |
| T2 | Remote-content packet capture, all 20 fixtures, with permissive controls | C | `docs/testing/external-content-capture.md` | isolated VM, canary host, capture | Permissive run produces traffic; hardened run produces none **except the known linked-video case** | captures, canary logs, hashes |
| T3 | **Linked-video regression** (PPTX and ODP) | C, with an automated part | `docs/testing/external-content-capture.md` section 4 and `docs/testing/firewall-network-isolation.md` sections 2 and 5 | as T2 | Without firewall rules: `NSPlayer/WMFSDK` requests from `soffice.bin` (known failure, the baseline). With rules: no request | captures |
| T4 | Firewall network isolation (install, verify, remove) | C | `docs/testing/firewall-network-isolation.md` | isolated VM; **owner approval before `-Apply`** | See that guide's section 9 | captures, command output, rule counts |
| T5 | Manual Writer, Calc, Impress editing, Hindi/Unicode, fidelity, shutdown | B | `docs/testing/manual-document-checklist.md` | one test machine | every row PASS, or a documented FAIL | filled checklist, screenshots |
| T6 | Offline clean-machine validation of the whole product | C | `docs/testing/offline-clean-vm.md` | clean VM, offline installer (P1-14 build) | zero external connections from the product and its children | captures |
| T7 | Rerun the automated suite on a second machine | A | `README.md`, `scripts\check.ps1` | developer setup | same counts, or differences explained | `reports\checks\<time>\` |
| T8 | Working copies, save-back, recovery after a restart | B | `docs/testing/manual-document-checklist.md` section G | a build with opening enabled **(not possible yet: the ADR 0003 gate)** | every row PASS, or a documented FAIL | filled checklist |
| T9 | Macro documents shown and never run; Macro Security Center | B | same checklist, section H | one test machine | every row PASS, or a documented FAIL; H6 reported either way | filled checklist |
| T10 | Isolation experiment: restricted-token engine, brokered UNO, boundary macros | C | `docs/adr/0005-isolation-boundary.md` (evidence); `broker_trial.py` and `evaluate.py` in `scripts/experiments/low_integrity/` | a **test VM** (they run synthetic macros and touch HKCU test keys) | restricted: outside reads and writes denied while the control allows; create, edit and save work; macro file effects blocked; **record** process-spawn and COM behaviour, dialogs, saving and printing under restriction | `broker-trial.json`, `results.json` |
| T11 | Network protection deployment: install, upgrade, rollback, OEM clone, uninstall | C | `docs/deployment/network-protection.md` and `docs/testing/firewall-network-isolation.md` | VM, administrator, **owner approval** | per those guides | command output, exit codes, captures |

Order: T7, then T1, T5 and T9 (independent), then T2 → T3 → T4 → T11 on one lab, then T10. T6 needs the P1-14 installer and cannot start before it exists. T8 needs opening enabled, which needs the ADR 0003 gate: it cannot start yet.

## 3. Automated results already obtained (Group A)
Run on the owner's development machine on 2026-12-02 (`reports/checks/20261202T080732Z`, log `reports/check-20261202d.log`):
| Check | Result |
|---|---|
| ruff, mypy, eslint, Vitest (28 passed), frontend build | PASS |
| pytest | **614 passed, 12 skipped, 16 expected failures (xfail, strict)**; coverage 91.34% |
| Secret pattern scan | first run FAIL (a test variable named `secret`, a false positive); variable renamed; rerun **0 findings** (not a full-suite rerun) |
| Skips and expected failures | all explained in `docs/testing/skip-xfail-register.md`: 4 known linked-video failures, 12 + 12 cases with no working control. **None is a pass** |
Not in the automated results: everything in groups B and C below.

## 4. Expected results that look like failures but are known
| Observation | Meaning |
|---|---|
| `pptx-media` and `odp-media` fixtures: requests from `soffice.bin` with user agent `NSPlayer/… WMFSDK/…` with the hardened profile | **Known unblocked (FAIL).** The reason for ADR 0004. Not a lab fault |
| Six Writer fixtures (INCLUDEPICTURE, INCLUDETEXT, VML link, altChunk, frame, attached template) show no request even with protections off | The controls cannot be built: LibreOffice does not act on these. Reported as NOT VERIFIED, not as passes |
| The firewall rules do not stop the repository's own loopback tests | Windows Firewall does not filter loopback. Use the capture, not pytest, for firewall evidence |
| `Status` of the firewall script exits 12 before installation | Correct |
| Application: opening existing and Recent documents is refused (403) | Deliberate. Opening is disabled until the ADR 0003 gate passes |

## 5. Rules for testers
- Synthetic files only. Never open real or downloaded documents in LibreOffice on a test machine.
- Do not edit the scripts to make a result pass. If a script must change to run, send the change with the evidence.
- A result is **INVALID**, not a pass, if a positive control did not produce the expected traffic or access.
- Send evidence by the team's private channel only. It contains host names, account names and addresses.
- Report bugs with the template in `docs/alpha/INTERNAL-ALPHA.md`; suspected security issues privately to the security lead.

## 6. Returning results
Fill `docs/qa/REPORT-TEMPLATE.md` (one copy per tester per test), attach the evidence folder and its `SHA256SUMS.txt`, and send it to the owner. The owner records the outcome in `docs/inspection/traceability.md`. P1-10 stays open until every mandatory gate has a PASS with evidence or a formal owner decision.

## 7. Package contents
Listed in `MANIFEST.txt` with `SHA256SUMS.txt` after `scripts/qa/build_package.py` is run. Excluded on purpose: `reports/`, logs, data folders, keys, tokens, customer files, dependency trees.
