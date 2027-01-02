# AI.md: start here

Handover of Innovative Office AI for the next developer, or the next AI coding assistant. State of **2 January 2027**, branch `main`.

It says what the product is, what works, what is left, and what to do first. Where this page and the [acceptance ledger](docs/PHASE-ACCEPTANCE-CHECKLIST.md) differ, the ledger wins. Update both after every milestone.

## 1. In one minute

- **What it is:** an office suite for Mac, Windows and Ubuntu that works without internet. Writer, Sheets, Slides, PDF Studio, document OCR, a Hindi–English translator, an encrypted Secure Locker, a formula builder, templates, recovery and recent files.
- **How far it is:** 1908 of 2259 checks have passed (84.5%). 351 are open (15.5%). Only about 14 of those are ordinary programming; the rest wait for a decision, an outside expert or a purchase (section 5).
- **What is switched off on purpose:** opening Office files that the application did not make, running macros, and the AI Assistant.
- **What it is not:** ready for release. No phase is closed, no outside security review has been done, and nothing is signed for distribution.

| System | Passed | Open |
|---|---|---|
| Mac (Apple Silicon) | 650 / 756 | 106 (14.0%) |
| Windows x64 | 626 / 751 | 125 (16.6%) |
| Ubuntu 24.04 x64 | 632 / 752 | 120 (16.0%) |

A check counts each requirement once per system. It measures evidence, not effort, and it is not a safety statement. Windows and Ubuntu were tested on GitHub's hosted machines only, never on a person's own computer.

## 2. Rules that must not be broken

[CLAUDE.md](CLAUDE.md) has the full list, and [PRODUCT-CONTRACT.md](docs/specs/PRODUCT-CONTRACT.md) is the specification. The ones that matter every day:

1. **The product never uses the internet.** No cloud service, telemetry, online activation or remote file. It only talks to itself on `127.0.0.1`.
2. **Never claim a result that was not seen.** A skipped test or NOT RUN is not a pass. Credit a check only when a named test showed it on that system.
3. **Outside Office files and macros stay off** until the isolation has been reviewed by someone independent ([ADR 0003](docs/adr/0003-secure-document-opening.md), [ADR 0005](docs/adr/0005-isolation-boundary.md)).
4. **Do not start the AI Assistant (phase 15)** until the owner has decided how it should work (section 5).
5. **Push only when the owner agrees to those commits.** There is one branch, `main`. Never force a push.
6. **The repository is public.** No passwords, keys, customer files, signing material or built installers in it.
7. **No new dependency** without the owner's approval and a license check. Versions are pinned with hashes.
8. **Never claim** VAPT, RITES, GeM approval or full Microsoft Office compatibility.

## 3. How it is built

```
Window (pywebview)  ->  page (React, TypeScript)  ->  local service (Django on 127.0.0.1)
                                                          |
                         limited worker processes: PDF, OCR, translation, LibreOffice editor
```

| Folder | What is in it |
|---|---|
| `apps/desktop/ioai_launcher/` | Starts the service and the window. `shell.py` (Windows, shared), `macos.py`, `linux_window.py` |
| `apps/desktop/native/` | The editor process around LibreOffice: `macos_office.cpp` is used on all three systems, `windows_office.hpp` has the Windows parts |
| `apps/backend/core/` | Settings, locker, updates, logging, security middleware |
| `apps/backend/engine/` | Documents, PDF, OCR, translation, recovery. `mac_live.py` and the other `mac_*.py` files also serve Windows and Ubuntu, despite their names |
| `apps/backend/jobs/` | Worker processes and their walls: `windows_office.py`, `linux_office.py`, `macos_worker.py`, `process_runner.py` |
| `apps/frontend/src/` | The page |
| `scripts/packaging/` | Builds the Mac app, the Windows setup and the Ubuntu package |
| `scripts/qa/` | Checks in the real window. `editor_tour.py` holds the steps used on Windows and Ubuntu |
| `tests/` | `unit`, `contract`, `security`, `integration`, `engine`, `native` |

Each document is edited by a private copy of LibreOffice 26.8.3 in a closed process: `sandbox-exec` on the Mac, AppContainer on Windows, Landlock with seccomp on Ubuntu. [ADR 0014](docs/adr/0014-live-editor-on-windows-and-ubuntu.md) describes the last two and their open risks.

## 4. Set up, run, test

Follow [DEVELOPMENT.md](docs/DEVELOPMENT.md) for the tools, and for the language files that are not in Git. Parts of that page are older than this one. On a Mac, from the repository root:

```sh
uv venv --python 3.14 .venv
uv pip sync --python .venv/bin/python --require-hashes --config-file requirements/uv.toml \
  --only-binary :all: --no-binary proxy-tools --build-constraints requirements/build.lock \
  requirements/runtime.lock requirements/dev.lock requirements/test.lock
(cd apps/frontend && npm ci --ignore-scripts && npm run build)

export PYTHONPATH=apps/backend:apps/desktop
.venv/bin/python -m pytest -q -p no:cacheprovider tests/unit tests/contract
.venv/bin/python -m pytest -q -p no:cacheprovider tests/security
.venv/bin/python -m pytest -q -p no:cacheprovider tests/integration
(cd apps/frontend && npx tsc --noEmit && npx eslint . --max-warnings 0 && npx vitest run)
```

Last result on the Mac, on 2 January 2027: 270, 324 and 63 Python tests passed. The skipped ones need Windows or Linux. Keep the clone outside Desktop, Documents and similar folders: the tests refuse to run there, to protect personal files.

**Build the Windows app with the new editor.** Two scripts build a Windows package, and only one has the new live editor and ribbon. `scripts/packaging/build_alpha.py` gives the OLD editor (an embedded LibreOffice window with LibreOffice's own menu and toolbar): the app does not include the private engine, so it quietly falls back, with no error. `scripts/packaging/desktop_preview.py` gives the new editor, as on the Mac. It needs internet for the two fetch scripts, the Visual Studio C++ build tools (x64 compiler and a Windows SDK), Tesseract 5.4.0, and a Python environment with `requirements/runtime.lock` and `requirements/packaging.lock`. From the repository root, in PowerShell, with that environment active:

```powershell
git switch main; git pull --ff-only
Push-Location apps\frontend; npm ci --ignore-scripts; npm run build; Pop-Location
python -X utf8 scripts\dev\fetch_language_files.py C:\ioai-languages
python -X utf8 scripts\dev\fetch_office_engine_windows.py C:\ioai-office
$env:IOAI_PACKAGE_LANGUAGES = "C:\ioai-languages"; $env:IOAI_PACKAGE_OFFICE = "C:\ioai-office"
python -X utf8 scripts\packaging\desktop_preview.py
```

Close the old app, then run `build\preview\InnovativeOfficeAI-Setup\InnovativeOfficeAI-Setup.exe` and open the newly installed app: a Desktop or Start Menu shortcut made for an earlier package still opens the old one. The new editor on Windows has so far been tested only on GitHub's hosted machines ([ADR 0014](docs/adr/0014-live-editor-on-windows-and-ubuntu.md)).

**Build the Mac app.** Use a Python from python.org. With Homebrew's Python the build stops, because two extra libraries are not in the license list. This build also needs the packages of `requirements/packaging.lock`, Tesseract 5.5.3, the language files, the LibreOffice headers in `build/lo-test/include`, and an unused output folder:

```sh
export IOAI_MAC_DIST=<new empty folder> IOAI_TRANSLATION_MODELS=<folder with en-hi and hi-en>
<python> scripts/packaging/build_macos_app.py --english-ocr --hindi-ocr --translation \
  --office --office-engine <path to LibreOffice.app 26.8.3>
IOAI_TEST_BUNDLE="$IOAI_MAC_DIST/Innovative Office AI.app" \
  PYTHONPATH=apps/backend:apps/desktop:tests/native <python> -m pytest -q tests/native/test_mac*.py
```

**Windows and Ubuntu** are tested by GitHub Actions. There is one workflow, `.github/workflows/tests.yml`: each push to `main` gives one run named "Tests", with these parts as its jobs. The file also shows the exact steps to build on those systems.

| Jobs | Show |
|---|---|
| Service, Shared checks | Python and page tests, the package, the plain window |
| Recognition and translation | OCR, translator, PDF speed, the Ubuntu window |
| Windows editors, Ubuntu editors | The real window and the editors, in parts |
| Windows installation, Ubuntu installation | Install, start, upgrade, remove without internet |

A new push stops the run that is still going, so wait for it to end before pushing again. A push that changes only `.md` files starts nothing.

## 5. What is left: 351 checks

| Group | Open | Waits for |
|---|---:|---|
| AI Assistant and its parts | 152 | The owner's decision |
| Opening outside Office files | 81 | Independent security review |
| Macros | 65 | Independent security review |
| Licenses, legal papers, branding, organisation and OEM delivery | 30 | Legal expert, owner |
| Programming and testing | 14 | The next developer |
| Apple signing, notarization, Gatekeeper | 4 | Apple Developer account |
| Approval of the threat model | 3 | Owner and a security expert |
| Battery use | 2 | A real Windows and a real Ubuntu laptop |

### Programming and testing, in the order I would do it

| Check | System | State and next step |
|---|---|---|
| 20.01 Cold start | Windows | Limit 6 s. The first start after the files leave memory often takes 9 to 15 s (worst seen: 23 s), later ones mostly 5 to 6 s. The time goes into loading WebView2. Reading its files ahead did not help and was removed |
| 02.14 High-DPI | Windows | Needs a check at 150% or 200% display scaling |
| 06.40 Video in slides | Ubuntu | The test machine has no H.264 decoder. Choose a format or a system package that is legally safe to rely on |
| 21.48, 21.49, 21.51 Install without a terminal, developer tools or manual steps | Windows (21.48 also Ubuntu) | The setup exists. Show it on a clean computer |
| 19.27 Windows Defender | Windows | Scan the finished setup on a real Windows 11 |
| 21.04 WebView2 offline | Windows | Needs Microsoft's offline installer in the package: owner's approval and its license terms |
| 01.08, 19.02 Secure local transport | Windows, Ubuntu | The Mac loads the page without a network port. Decide whether an equal is possible in WebView2 and WebKitGTK |
| 21.05 File associations | Windows | Only useful after outside files may be opened |

### Decisions the owner has to make

- **AI Assistant.** The owner plans to use an online key later. That breaks rule 1 and the contract. Either the contract changes, or the assistant uses a model on the computer. Local-model code already exists (`engine/assistant*.py`, [ADR 0008](docs/adr/0008-offline-writing-assistant.md)).
- **Security review.** This frees the most: 146 checks. It should cover ADR 0003, 0005 and 0014, and the one LibreOffice function that is replaced in memory on Windows. Start with [approval-brief.md](security/threat-model/approval-brief.md).
- **Signing.** An Apple Developer account and a Windows code-signing certificate. Until then both systems warn the user.
- **Legal.** License review, privacy policy, end-user agreement, model licenses.
- **Branding.** Final name, logo and company details.

## 6. Known problems

- **The window sometimes does not open on hosted Windows** (twice on 2 January: `webview_guard_failed` and `webview_timeout`). The cause is not known. The log now keeps Windows' number as `webview_not_started`; look for it in the next failed run.
- **The Mac application built on 2 January** can report a finished job as `worker_crashed` now and then. This is corrected in the code since `53332ea`; build the application again.
- **A landscape Writer document** is saved without the `landscape` mark in DOCX. The page size itself is right.
- **Charts on Windows** pass their tests, but nobody has looked at one in a picture.
- **Undone tests on real machines:** printers, several monitors, screen readers, Hindi typing with a real keyboard, Windows 10 and 11 on a person's computer.
- **Old plans** are in `docs/archive/` and are not up to date. Some dated pages elsewhere in `docs/` also describe earlier states.

## 7. The first day

1. Read sections 1 to 3 here, then [CLAUDE.md](CLAUDE.md) and the contract.
2. Set up the project and run the tests of section 4. They should match the numbers there.
3. Read the top three entries of [progress.md](docs/progress.md).
4. Open the last runs on GitHub Actions and note what failed.
5. Take the window that sometimes does not open (section 6): read the last "Tests" run, find Windows' number, then look for the cause.
6. Ask the owner about the decisions in section 5, the security review first.

**After every task:** run the tests, credit or take back checks in the ledger, add an entry to `docs/progress.md` (what was built, what works, what was verified, what failed), commit to `main` locally, and ask the owner before pushing.

## 8. Where to look

| Question | File |
|---|---|
| What is each folder and document for? | [docs/README.md](docs/README.md), [scripts/README.md](scripts/README.md), [apps/README.md](apps/README.md), [tests/README.md](tests/README.md) |
| What exactly is open? | [PHASE-ACCEPTANCE-CHECKLIST.md](docs/PHASE-ACCEPTANCE-CHECKLIST.md): a dot means open |
| What happened, and why? | [progress.md](docs/progress.md), newest first |
| Is a feature built, working, verified? | [FEATURE-VERIFICATION-MATRIX.md](docs/FEATURE-VERIFICATION-MATRIX.md) |
| Why was it built this way? | [docs/adr/](docs/adr/) |
| What does the contract say about …? | [INDEX.md](docs/specs/INDEX.md), a line map |
| How does a person use or install it? | [docs/guides/](docs/guides/) |
