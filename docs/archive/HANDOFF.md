# Handoff: features and security blockers
**Old page (8 December 2026, Windows only). Start with [AI.md](../../AI.md).**

As of 2026-12-08, branch `feature/office-protection`. Everything below comes from one Windows 11 development computer. The per-feature record is [FEATURE-VERIFICATION-MATRIX.md](../FEATURE-VERIFICATION-MATRIX.md); where this page and the matrix differ, the matrix wins.

## Position
| | PASS | PARTIAL | FAIL (no code) | BLOCKED | NOT TESTED |
|---|---|---|---|---|---|
| Implemented | 30 | 8 | 5 | 0 | 0 |
| Working | 18 | 6 | 0 | 14 | 5 |
| Verified | 5 | 28 | 0 | 2 | 8 |

43 features. **No phase gate is closed.** The threat model is **not approved**.

Last full check (2026-12-08, `20261208T081644Z`): all steps passed; Python 863 passed, 12 skipped, 16 xfailed, coverage 86.70%; interface tests 75 passed. One interface test needs about 4 of its 5 seconds on the development computer and has timed out once. Skipped and expected failures are not passes ([testing/skip-xfail-register.md](../testing/skip-xfail-register.md)).

## Security blockers
| # | Blocker | What it stops | Action needed | Who |
|---|---|---|---|---|
| B1 | LibreOffice has no verified isolation. AppContainer cannot run it (ADR 0002); the restricted-token design (ADR 0005) exists as an experiment only | Create, open, edit, save, macros | Approve ADR 0005; build the launcher; run its probes on a test VM | Owner, developer |
| B2 | Network enforcement for LibreOffice never installed or captured. The product and installer can now set it up (2026-12-08), but that has never run with administrator rights. **A linked video is fetched by LibreOffice** when opened inside it (the application's validator refuses such files) | Same | Decide ADR 0005 D1-D3, then run section 4a on a test VM and capture traffic: [testing/firewall-network-isolation.md](../testing/firewall-network-isolation.md), [testing/external-content-capture.md](../testing/external-content-capture.md) | Owner approval, tester |
| B3 | Second Windows account test not run | Phase 1 | [testing/cross-user-verification.md](../testing/cross-user-verification.md) | Tester |
| B4 | Offline clean-VM install and capture not run | Any "offline" claim, Phase 1 | [testing/offline-clean-vm.md](../testing/offline-clean-vm.md) | Tester |
| B5 | No independent security review or VAPT | Release | Engage a reviewer | Owner |
| B6 | No production signing key, key custody or code signing | Licensing, updates, installer | Decide custody and signing. **Never commit a private key** | Owner |
| B7 | Licence texts and advisories of Tesseract's native libraries, and of Intel's OpenMP runtime shipped with CTranslate2, not reviewed; `proxy-tools` ships no licence text | **Distributing any package** | Legal and security review | Owner |
| B8 | ZAP and Gitleaks not run; `npm audit` reported a development-only `cross-spawn` advisory whose update needs approval | Phase 1 | Approve the tools and the update | Owner |

Parser container limits (UDP egress, drives without access lists) are in [adr/0006-parser-container.md](../adr/0006-parser-container.md). Translation limits are in [adr/0007-offline-translation.md](../adr/0007-offline-translation.md). Older residual risks: [security/threat-model/approval-brief.md](../../security/threat-model/approval-brief.md) (written 2026-12-02; some items have moved on since).

## Rules that stay in force
- Keep document opening and macro execution off until their acceptance criteria pass. Do not weaken a gate to make a control work.
- Do not change expected failures, coverage thresholds or acceptance criteria to get a pass.
- Install firewall rules and extra accounts only on a test machine, with the owner's approval.

## Work that can proceed now
Decisions wanted (details in [adr/0005-isolation-boundary.md](../adr/0005-isolation-boundary.md)): **D1** approve the rules run on a test VM; **D2** use a private LibreOffice copy, so the rules do not affect the user's own LibreOffice (recommended); **D3** allow the restricted-token launcher to be built as switched-off product code.

1. Licensing: the owner decides which features each edition includes; update installation is built (2026-12-08).
2. Writing assistant: choose a runtime and model; check licence, size and memory before downloading.
3. Recognition on real scans and photographs; a Hindi reader's review of translation.
4. Installer and OEM work (script installer today, no MSI), performance measurements.

## Where things are
Tasks: [tasks.md](../tasks.md). History and incidents: [progress.md](../progress.md). Test evidence named in these files lives in the local `reports/` folder, which is **not in Git**; ask the maintainer for a specific item.
