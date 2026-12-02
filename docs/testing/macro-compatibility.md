# Macro compatibility and security measurements (addendum 001)
Measured 2026-12-02 on one Windows 11 machine with LibreOffice 26.8.3.1, synthetic and harmless macros, in temporary folders. Evidence: `reports/macro-20261202/` (`macro-compat.json`, `macro-roundtrip.json`, `validator-corpus.json`) and `reports/isolation-20261202/`. Tests: `tests/engine/test_macro_compat.py`, `test_macro_roundtrip.py`, `test_validator_macros.py`, `test_workcopy*.py`, `test_macro_policy.py`.

**No claim of Microsoft VBA compatibility is made.** No Microsoft Office is installed here, LibreOffice cannot author VBA projects (`vbaProject.bin`), and no genuine Office-made macro document was available. Everything below about "VBA" is LibreOffice's own VBA-style Basic (`Option VBASupport 1`), which is a different thing from importing a real VBA project.

## 1. What the product does today
| Capability | State |
|---|---|
| Preserve macros in documents it opens and saves | ODF Basic: measured byte-identical through a real LibreOffice save. OOXML/VBA: save-back is refused if the project would change; real VBA preservation is **NOT RUN** (below) |
| List the macros a document carries (Macro Manager, read-only) | Implemented |
| Macro Security Center (policy, why nothing runs) | Implemented; one mode selectable ("Disable all macros") |
| Run macros, create, edit, record, Basic IDE, signing, trusted publishers, administrator policy, controlled Python | **Not implemented.** Execution is disabled in every mode until the isolation gate is verified (ADR 0005) |

## 2. Preservation, measured
| Test | Result |
|---|---|
| LibreOffice saves an ODS, ODT or ODP that carries a Basic module, with macros **disabled**, after an edit | The macro parts (`Basic/Standard/Module1.xml`, `script-lb.xml`, `script-lc.xml`) are **byte-identical** afterwards (TEST-MAC-20) |
| Macro-enabled OOXML written by LibreOffice (XLSM, DOCM, PPTM) | A valid macro-enabled container is written, with the macro-enabled main content type, but **no VBA project**, so there is nothing to preserve. Whether LibreOffice preserves a **genuine** VBA project through an edit is **NOT RUN** (needs a genuine file) |
| Save-back guard | Refuses to write the original if the edited copy's macro parts differ by one byte, are missing, or were added (TEST-WC-30, 31); passes real LibreOffice output (TEST-WC-51) |
| Validator | Recognises macro-bearing ODF (`Basic/`, `Dialogs/`, `Scripts/python/`) and OOXML (`vbaProject.bin` reached by a relationship from the main part with exactly the VBA content type, signature part from the project; a part is never treated as VBA by its name alone; review 4 NEW-1) as macro-bearing without parsing them; refuses legacy XLM macro sheets, OLE objects, ActiveX, other script languages, and a macro-enabled package under a macro-free extension |
| Input filters for XLSM, DOCM, PPTM | Verified with the real LibreOffice (window appears; a wrong filter does not open) |

## 3. LibreOffice's VBA-style Basic: what ran (TEST-MAC-40)
Each construct ran alone, in a macro that writes a sentinel as its last step (a module with a compile error silently does nothing and still reports success, so success without the sentinel is not counted).
| Construct | Result |
|---|---|
| `Range("A1").Value = 5`, `Cells(2, 1).Value`, `Range(..).Formula`, loops and arithmetic, string functions, `Worksheets.Count`, `ActiveSheet.Name`, `Selection` | Ran, effects read back correctly (5, 7, formula present, 55, `ABC3`, 1, `Sheet1`, 9) |
| `Interior.Color`, `Font.Bold` | Ran to the end; **the visual effect was not verified** |
| `Application.Version` | Ran; returns a LibreOffice constant (`11`), not Excel's version |
| `CreateObject("Scripting.Dictionary")` (Windows COM) | Ran. This is a **Windows-specific COM dependency**: it does not exist on Linux or macOS |
| `On Error Resume Next` with a division by zero | **Did not run to the end; cause not found.** Not claimed either way |
| `MsgBox` | NOT RUN (a dialog blocks a headless engine) |

**Not measured** (each is an unsupported or unknown area, listed rather than assumed): VBA objects such as `Workbook`, `Application.Run`, `UserForm`, events, `Declare` Windows API calls, `Shell`/`WScript.Shell`, ActiveX and OLE controls, Outlook or other COM automation, `Dir`/file system objects beyond basic file I/O, and any real Excel, Word or PowerPoint VBA project. Cross-platform differences: COM automation and Windows API declarations are Windows-only; Linux and macOS behaviour is untested.

## 4. Why execution stays disabled (TEST-MAC-41)
With a permissive profile and **no boundary**, a macro in the engine (normal token): wrote a file outside its work folder, read a file outside it, and made an HTTP request (user agent `LibreOffice`, loopback). Under the **restricted token** engine (ADR 0005), the file write and the read were **blocked**; the network request **still happened**, because a token does not restrict the network. Program firewall rules are the network control (ADR 0004; not installed anywhere; NOT RUN). Starting a program from a macro and COM automation were not exercised on this machine (NOT RUN: isolated VM).

## 5. Containment of misbehaving macros
| Test | Result |
|---|---|
| A macro in an endless loop | Ended by the deadline at 15 s; no process left (TEST-MAC-42) |
| A macro that allocates 1.2 GB under a 700 MB job limit | The allocation failed inside LibreOffice (`bad_alloc`); no process left (TEST-MAC-43) |
| Crash recovery of unsaved macro edits | **NOT RUN** (macro editing does not exist) |

## 6. Not done and why
| Item | Why |
|---|---|
| Macro recording, creation, editing, Macro Manager editing, Basic IDE | Need macro execution enabled in an engine; only after the gate (experimental, isolated VM) |
| Signed macros, invalid and tampered signatures, trusted publishers | No certificate infrastructure or signature verification implemented. The validator only records that a signature part exists |
| Enterprise policy | Design only |
| Genuine VBA project import, round trips, VBA compatibility percentage | No Microsoft Office and no genuine fixtures. A hand-written MS-OVBA writer would test the importer, not Excel compatibility, and was not built |
| Python scripting | Inventoried (`Scripts/python/`); execution not implemented |
| Automatic on-open and on-close events | Events are counted and never run. Earlier measurements (headless and visible) show them blocked with the shipped profile and run with a permissive one |
