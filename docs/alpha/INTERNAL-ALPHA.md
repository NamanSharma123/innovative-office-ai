# Innovative Office AI: internal alpha (team testing only)
Audience: Innovative AI Solutions engineers and testers. **Not a product release. Not commercially ready. Not for customers, inspectors or buyers.** Nothing here has been published or distributed; this build is run from source on test machines. No installer, signing, offline bundle or update channel exists yet.

## 1. What this build does
- Desktop window (pywebview) with a local dashboard, served from a loopback-only service (127.0.0.1, random port, per-launch token the page cannot read).
- Creates a blank Writer (DOCX), Sheets (XLSX) or Slides (PPTX) document at a location you choose in the Windows Save dialog, then opens it in **LibreOffice's own window**. The application does not embed an editor.
- Jobs page (shows document creation and database backup jobs), database backup button, engine and diagnostics views.

## 2. What it deliberately does not do
| Not available | Why |
|---|---|
| **Opening existing documents and Recent** | Turned off in code until the secure opening design (ADR 0003) is implemented and its gate passes. This is a mandatory product feature that is postponed, not removed |
| PDF, OCR, translation, voice, AI generation, DOCX generation from a prompt, licensing, installers | Later phases. The dashboard marks them "planned" |
| Linux, macOS | Windows only so far |

## 3. Known limitations and security restrictions (read before testing)
1. **No operating-system sandbox.** LibreOffice runs with your Windows rights. A flaw in LibreOffice could act as you. Therefore the application only ever opens a blank document it has just created.
2. **Do not open real, confidential or downloaded files in the LibreOffice window the application starts.** The application cannot stop you doing so from inside LibreOffice (File > Open), and a **linked video in a presentation is requested from the network by Windows even with the hardened settings** (measured). Use synthetic test files only.
3. Hardened LibreOffice profile: macros off, link updates off, update checks and crash reports off. These are settings, not a guarantee, and a user can change them inside LibreOffice.
4. A new LibreOffice profile is created each launch (a security fix), so LibreOffice preferences are not kept, and opening is about 1 s slower. After an editor crash you may see "Document in use".
5. The editor window deliberately stays open when you close the application, so unsaved work is not lost.
6. Same-user programs and administrators can read this application's data. Not defended.
7. Not verified: other Windows accounts against the application (cross-user test **NOT RUN**), a packet capture on a clean offline machine (**NOT RUN**), screen readers, 4 GB machines, large documents, cold start, installed and packaged builds, non-Windows platforms.
8. Performance figures in `docs/benchmarks/baseline.md` are single-machine measurements, several are targets missed or not measured.
9. Two developer options (`--data-dir`, `--ui-dir`) exist and must be removed from any package.
10. This build has **not** had an independent security review, VAPT, CERT-In or RITES/GeM assessment, and makes no claim of Microsoft Office compatibility beyond the fixtures tested.

## 4. Test machine rules
- A test machine or VM that holds **no real documents**. Create test files only in a new folder such as `C:\IOAI-Test`.
- Windows 11 x64, LibreOffice **26.8.3** installed for all users in `Program Files`, Python 3.14.10 and Node as in `README.md`.
- Do not install other software, change firewall or permission settings, or create accounts as part of normal alpha testing. The cross-user test has its own guide.
- Do not copy this build, its data folder, logs or reports outside the team. Logs are redacted but the folder names can reveal your files.

## 5. Set up and run (from source)
Follow `README.md` (developer setup). Then:
```powershell
Push-Location apps\frontend; npm run build; Pop-Location
.venv\Scripts\python.exe -m ioai_launcher
```
Data: `%LOCALAPPDATA%\InnovativeOfficeAI`. Close the window to stop the service. Remove the data folder to reset.

## 6. What to test
| Area | Document |
|---|---|
| Create Writer, Sheets, Slides; type, format, save, reopen from the folder; Hindi/Unicode; shutdown | `docs/testing/manual-document-checklist.md` |
| Second Windows account against the application | `docs/testing/cross-user-verification.md` (needs two accounts and an administrator) |
| Offline behaviour with a network capture on a clean VM | `docs/testing/offline-clean-vm.md` |
| Automated checks | `.\scripts\check.ps1` (full output in `reports\checks\<time>\`) |
| Remote-content tests | `.venv\Scripts\python.exe -m pytest tests\engine\test_external_content.py -rxX`. About 15 minutes; opens many LibreOffice windows; **4 known expected failures (linked video)** |

## 7. How to report a bug
Use the template below. One issue per report. **Never attach real documents, tokens, or the whole data folder.** For a suspected security problem, report it privately to the security lead and do not post details in the team's general channel.

```
Title: <one line>
Severity guess: Critical / High / Medium / Low / Cosmetic      Security-related: yes / no / unsure
Build: commit <git rev-parse --short HEAD>   Tester:        Date (UTC):
Machine: Windows build <winver>, RAM, VM or physical, display scale
LibreOffice version:                          Account type: standard / administrator

Steps to reproduce (numbered, exact clicks and text; synthetic file names only):
1.
2.
Expected result:
Actual result:
Frequency: always / sometimes (n of m tries) / once
Evidence: screenshot file names; the request ID shown in the error (not the token); relevant lines from
  %LOCALAPPDATA%\InnovativeOfficeAI\logs (check them for personal data before sharing)
Did LibreOffice or the application still run afterwards? Any leftover soffice/python processes or lock files?
Workaround:
Related requirement or test ID, if known:
```

## 8. Alpha exit conditions
This alpha ends when the team lead says so. It does not approve P1-10, the threat model or any release. P1-10 stays open until its mandatory gates pass (see `docs/progress.md` and `security/threat-model/approval-brief.md`).
