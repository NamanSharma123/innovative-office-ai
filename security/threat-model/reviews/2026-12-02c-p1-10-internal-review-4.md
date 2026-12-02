# Internal review 4 (static): working copies, macro mode, verification of H1-H6
Date: 2026-12-02. Reviewer: the read-only security-reviewer agent (code reading only; it ran no tests). **Not a VAPT, not a certification.** Exposure today: opening user files is disabled and macro execution cannot be enabled, so none of these is exploitable in the current build; they block enabling opening.

## Review 3 High findings
| ID | Verdict | Disposition |
|---|---|---|
| H1 | Holds | none |
| H2 | Partial (macro mode picked VBA parts by name) | **Fixed** (NEW-1) |
| H3 | Holds; minor gap L-2 (bytes after the end-of-central-directory record) | Open (L-2) |
| H4 | Partial (macro parts never parsed; script URLs unchecked in macro mode) | **Fixed** in part (NEW-2, NEW-3); LibreOffice behaviour for linked libraries not measured |
| H5 | Holds | none |
| H6 | Holds; Group Policy rules are reported ineffective (fails closed) | Documented |

## New findings and dispositions
| ID | Sev | Finding | Disposition | Test |
|---|---|---|---|---|
| NEW-1 | High | A part with "vbaproject" in its name skipped every content check in macro mode | **Fixed**: opaque only if the target of an allowed relationship, exact VBA content type; others scanned normally; vbaData.xml scanned as XML | TEST-MAC-07 |
| NEW-2 | High | Basic/Dialogs XML never guarded or checked for links | **Fixed**: XML guard (only LibreOffice's exact DTD-reference doctype tolerated) and refusal of `library:link="true"` and external hrefs. Whether LibreOffice would resolve a linked library at load is **unmeasured** | TEST-MAC-08 |
| NEW-3 | Med | Macro mode accepted application/share script URLs in every ODF | **Fixed**: only `location=document`, only when macro parts exist; bindings recorded | TEST-MAC-09 |
| NEW-4 | Med | Replacing a modified original could overwrite a newer version without backup | **Fixed**: the backup is hashed and the original must still match it immediately before the replace | TEST-WC-18 |
| NEW-5 | Med | Backups of "their version" deleted automatically with the session | **Partly fixed**: sessions holding such a backup are no longer pruned. **Open:** discard still removes backups; no restore UI; retention wording in the UI | none yet |
| NEW-6 | Med | Save-back trusted the stored original path | **Fixed**: validated again (no links, same path) before any write | TEST-WC-19 |
| NEW-7 | Med | Reopen skipped the gate and the validator | **Fixed**: gated on opening, the copy is validated and the validated hash is passed to the launcher; unknown suffix is a structured error | covered by test_documents_api |
| NEW-8 | Med | Macro guard compared only the event count | **Fixed**: bindings are part of the signature | test_workcopy macro tests |
| NEW-9 | Med | VBA import options default; hostile `vbaProject.bin` parsed by LibreOffice | **Open**: decide and measure (for example VBA `Executable=false`); residual risk recorded | none |
| NEW-10 | Med | ADR 0005 overstated the file boundary | **Fixed** (wording): limited to user-only ACLs; probes of `D:\`, `C:\Users\Public`, Users-readable files listed as NOT RUN; process spawn from a macro NOT RUN | n/a |
| L-1..L-7 | Low | mtime-only unchanged check; polyglot tail bytes; signature substring; Save As may drop VBA without warning; no per-session lock; some unstructured 500s; ADS/MOTW and hard links lost by replace | **Open**, recorded | none |
| L-8 | Low | macro-compatibility wording | **Fixed** | n/a |

## Not reviewed
Tests were not run by the reviewer; auth/CSRF middleware, core/atomic.py, private_dirs.py, frontend api/reasons, experiments (searched only), QA package and firewall scripts.
