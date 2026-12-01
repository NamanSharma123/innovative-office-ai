# Internal security review — P1-10 and the unreviewed fixes
Date 2026-12-01. Reviewer: the project's read-only `security-reviewer` AI agent (user-approved). Scope: commits 3123d25, b91362a, fac2c13 and the change disabling the opening of user files. **Static reading only. Not independent VAPT, source-code audit or certification.**

No Critical or High findings. The reviewer found no API route that can open a user's file (open, recent, retry, replay, restart). H1, H2, H5, H6, H10 verified; H3 for files only; H4 partial; H9 incomplete (J9).

| ID | Severity | Finding | Disposition (developer-verified; fixes not re-reviewed) |
|---|---|---|---|
| J1 | Medium | A read-only client of the editor's instance pipe can stall later launches while success is reported | **Reproduced**, then FIXED: new random profile per launch; early exit reported (TEST-SEC-30). Read-only access was simulated by the same user; second account NOT RUN |
| J2 | Medium | Editor pipe name predictable, so another user could create it first | Stable name **reproduced**; FIXED by the per-launch profile. Pre-creation by a second account NOT RUN |
| J3 | Low | UNO pipe accepts read-only connections (availability only); names are listable | ACCEPT proposed. Access list measured; regression test TEST-SEC-24 |
| J4 | Low | New document could be swapped before the editor opened it | FIXED: SHA-256 compared before launch (TEST-SEC-31). The last instant remains (R-F) |
| J5 | Medium | Engine folder trusted without checking who can write it | FIXED: owner and access lists of folder, programs and parents checked; Program Files from the machine registry (TEST-SEC-32). Files other than `soffice.exe`, `soffice.bin`, `python.exe` are covered only through their folders' inheritance, which is not walked |
| J6 | Low | Editor profile contents unchecked | FIXED: each profile is created new inside a private root |
| J7 | Low | Stale lock stopped hardening being re-applied | FIXED by the per-launch profile |
| J8 | Info | "Opening disabled" covers the application only | OPEN, documented (R-G) |
| J9 | Low | Output paths not re-checked after resolution; special reparse folders accepted | FIXED (TEST-NAT-02) |
| J10 | Info | Engine reply stored unvalidated | FIXED: three integer keys only |
| J11 | Low | Version gate wider than tested | FIXED: 26.8.3 only |
| J12 | Low | Personal-folder test guard gaps | FIXED: real known folders, `\\?\` forms, process command lines, link events; harness must run under TEMP. It cannot see non-Python programs |
| J13 | Info | Source-scan test could be bypassed by `setattr` | Accepted beside the real HTTP test |
| J14 | Info | pywebview logs dialog error text | No change: that logger goes through the redacting formatter (not separately tested) |

Cost of J1/J2/J6/J7 fix: LibreOffice preferences are not kept between launches, and opening takes about 1.2 s longer (baseline).

## Not reviewed
Logging redaction, parts of jobs and launcher modules, most frontend and test files, ADR 0002, LibreOffice source (J1–J3 mechanisms are the reviewer's background knowledge, J1 and J2 then reproduced here), and **all changes made after this review**: the J fixes, UI changes, new tests and cross-user scripts.
