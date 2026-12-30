# Apple Silicon development builds — 30 December 2026

The 29 December build used `c687098`, including the earlier `a0213d6` macOS spike. This is a local development image for synthetic testing. AI Assistant stays paused. The Windows editor is unchanged.

## Install and run

**Historical 29 December image:** copy the entire Innovative Office AI folder from that image into ~/Applications as Innovative Office AI ARM64; its legacy Engine directory must stay alongside the app. Quit before replacing a build. Keep the old folder until verification finishes. To uninstall, quit and move the installed folder to Trash. This leaves the user data intact.

**Self-contained build (30 December).** the build puts the pinned engine inside the suite's .app. The new development DMG is intended for one-app drag installation; it refuses incomplete office/OCR payloads. Do not mix the new source launcher with a legacy sibling-engine bundle. Rebuild into a new directory and verify before replacing any working installation.

```sh
export IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Standalone/Innovative Office AI.app"
open "$IOAI_TEST_BUNDLE" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-Standalone"
"$IOAI_TEST_BUNDLE/Contents/MacOS/Innovative Office AI" --check --isolation --data-dir "$(mktemp -d /private/tmp/ioai-check.XXXXXX)"
PYTHONPATH=apps/backend:apps/desktop .venv/bin/python -m unittest tests.native.test_macos_shell tests.native.test_macos_parsers tests.native.test_mac_workspace -v
```

## Build on a prepared ARM64 development machine

Used framework Python 3.14.2, uv, Node 22.20.0, Apple clang and the locked dependencies. Stage the following outside source control before building.

- Verified LibreOffice 26.8.3.1 ARM64 image SHA-256 `66524a2350123ab7dfd48c76be86f3e8e371fb2e2acb606cd0e734e9aa455454`. Copy the signed app with ditto to a local staging directory. The helper verifies the engine identity and code hash before processing. Avoid cloud-synced staging paths that add metadata and invalidate strict verification.
- Copy LibreOfficeKit.h and LibreOfficeKitTypes.h from LibreOffice/core revision `082986e0cae7a351ff1aec9515dba3c453aec5c0`, include/LibreOfficeKit, into build/lo-test/include/LibreOfficeKit.
- Tesseract 5.5.3 under /opt/homebrew/Cellar/tesseract with English data, tessdata_fast 4.1.0 hin.traineddata and LICENSE in build/languages, and both verified OPUS-MT int8 directions with README and LICENSE. The builder checks pinned files and expects an unused destination.

```sh
python3 -m venv .venv
uv pip install --require-hashes -r requirements/runtime.lock -r requirements/packaging.lock
uv pip install --require-hashes -r requirements/test.lock
npm --prefix apps/frontend ci --no-audit --no-fund
npm --prefix apps/frontend run build
export IOAI_MAC_DIST="$(mktemp -d /private/tmp/ioai-dist.XXXXXX)"
export IOAI_TRANSLATION_MODELS="$HOME/Library/Application Support/InnovativeOfficeAI/translation-models"
export IOAI_MAC_ENGINE="$HOME/Applications/Innovative Office AI ARM64/Engine/LibreOffice.app"
# The path above is an example of an existing verified build-machine engine; adjust it only on the build machine.
PYTHONPATH=apps/backend:apps/desktop .venv/bin/python scripts/packaging/build_macos_app.py --english-ocr --hindi-ocr --office --office-engine "$IOAI_MAC_ENGINE" --translation
bash scripts/packaging/macos_development_dmg.sh
```

## Historical 29 December acceptance matrix

One ARM64 development Mac with 8 GB RAM. The installed executable launched via Launch Services. A separate instrumented Cocoa window used the source launcher with installed UI assets, packaged workers and synthetic picker callbacks in a temporary profile. WKWebView snapshots and logs stay local. All 48 scripted steps and two restart checks passed. These are limited functional observations. Manual acceptance remains open.

| Area | Observed | Still open |
|---|---|---|
| Startup and shutdown | Installed Home screenshot, first API success, 21 UI files, debug off. Isolation check and instrumented windows exited cleanly. | Installed interactive quit with dirty drafts, offline traffic capture, physical keyboard, clipboard and native picker interaction |
| Window and themes | Key test window resized to 1170 points at 2x. System, light and dark selection saved. | Manual accessibility, multi-display, Adaptive Ribbon alignment and focus transitions |
| Writer and templates | Filled a template, edited English and Hindi, exported DOCX and PDF, resumed the matching session export. Heading verified in DOCX. | Full formatting, direct canvas editing and IME composition |
| Sheets and Formula Builder | XLSX retained SUM and cached 42 from 10, 25 and 7. Formula Builder returned 35. | Arbitrary formulas, workbook editing and general imports |
| Slides | Two-slide PPTX with Hindi on slide two, engine reopen and rendered preview | Rich layouts, animations and direct manipulation |
| Recent and Recovery | Session exports listed. Tab switch preserved content. Opt-in private copy restored after restart. | Persistent general history, crash testing during delayed autosave, quit guarantees |
| PDF Studio | Two synthetic files merged, preview and reopen exercised | Full operation matrix on installed app |
| OCR | English image recognized. Packaged mixed OCR read English and Hindi from a rasterized Writer export. | Accuracy corpus and all export modes |
| Offline Translator | Both directions produced expected scripts with bundled models. Substituted pack refused. | Quality review and disconnected machine test |
| Secure Locker | Unlocked synthetic output matched original byte for byte | Independent review |
| Settings, diagnostics and jobs | Refreshed diagnostics and observed completed backup job | Upgrade and restore on a clean machine |
| Tests | 133 frontend, 12 platform and 14 native tests passed. Targeted Ruff checks passed. | Full regression and independent acceptance |

## Measurements

A single launch took 3.606 s to the visible window and 4.224 s to window plus first successful API. A one-second idle CPU sample for the main process was 1.7%. Main RSS was 90.6 MiB. Newly observed WebKit GPU, networking and content helpers used 16.5, 3.6 and 44.2 MiB. The approximate sum of 154.9 MiB may count shared pages twice. PID timing gives approximate attribution. This excludes later export workers and is not peak memory.

In the instrumented run, Sheets controls appeared in 117 ms, Slides in 56 ms, Templates in 437 ms and a tab switch took 57 ms. Save through preview took 5.531 s for DOCX, 4.774 s for XLSX and 5.127 s for PPTX. Writer PDF export took 4.963 s. These timings include polling. An earlier standalone engine sample reached 230391808 bytes maximum RSS. No interactive typing latency or total peak claim.

## Host decision and release gates

Keep the ADR 0010 LibreOfficeKit path for restricted drafts. WKWebView controls edit typed data. A short-lived worker saves and reopens the generated document, then renders a tile. This demonstrates conversion and rendering. Several seconds per export preclude using this path for each keystroke. A continuous editor needs a protected, signed service with persistent document state, tile invalidation, selection, keyboard and IME mapping, fixed commands, ribbon and viewport coordination. Evaluate XPC and App Sandbox before allowing untrusted inputs. No standalone editor or public UNO endpoint is used.

Save creates a new file. Up to ten session exports can be matched by digest to in-memory snapshots. External Office files remain blocked. Recovery is opt-in and unencrypted, with a 700 ms delay after changes. Explicitly save before quitting. The macOS native relay retains App-Bound navigation and adds authentication outside JavaScript. The current development worker uses sandbox-exec with file, network and child-process checks. This does not establish production isolation. Independent macro, external-resource, filesystem, network and credential review is outstanding.

The development DMG passed image verification, installation to a new directory and strict signature checks for both bundles. The suite is ad-hoc signed. Developer ID, hardened distribution, notarization, clean-machine installation, upgrade, uninstall, Intel testing and full dependency review remain open. Retain engine notices and review corresponding source obligations, trademarks, OPUS-MT attribution and conversion notices, OCR licenses and transitive native libraries including Python wheels and OpenMP before redistribution.

## Editor workspace on 30 December 2026

Local development branch based on 70aba27. The Editors app is a separate ad-hoc signed copy of the installed ARM64 runtime with the new compiled UI, a separate app identifier and a private Editors data folder. It uses the existing sibling Engine directory. Original installs and profiles are unchanged. No production signing or notarization.

The existing Mac draft editor now uses the shared editor layout. Draft input remains in WebKit. LibreOfficeKit renders the export after a pause when Live preview is on. Only one request runs at a time. Rendering the changed Writer heading took about 15 seconds during testing. Writer preview covers the first page, Sheets calculates same-column sums over preceding rows, and Slides supports title and body text. A persistent interactive LibreOffice surface, arbitrary formatting, and opening untrusted files remain outstanding. The AI view follows this source baseline's paused state.

Run from the repository root with the pinned environment and paired engine.

```sh
npm --prefix apps/frontend run build
npm --prefix apps/frontend run lint
npm --prefix apps/frontend test
export PYTHONPATH=apps/backend:apps/desktop
export IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Standalone/Innovative Office AI.app"
.venv/bin/python -m unittest -v tests.native.test_mac_workspace
.venv/bin/python scripts/qa/macos_editor_window.py
open "$HOME/Applications/Innovative Office AI ARM64/Innovative Office AI Editors.app"
```

A source launcher and the local Suite helper exercised synthetic content in a temporary profile. The first run left Writer during preview. The repeated run passed 17 checks, then the final run passed 20 including live render after changing the heading. The screenshots in reports/mac-editor are WKWebView snapshots of this test. Four native tests covered draft limits, recovery, formula restrictions and DOCX, XLSX, PPTX and PDF round trips. The separately launched Editors app has identical frontend assets, passed strict ad-hoc signature verification and reported parser checks and clean shutdown in self-check mode. The packaged GUI was launched separately. The automated interactions used the source launcher.


## Self-contained packaging slice (30 December 2026, Linux source verification)

The rewritten Apple Silicon development builder requires the pinned original LibreOffice.app when `--office` is selected.
It copies it into `Contents/Helpers/LibreOffice.app`, leaves its vendor signature intact, verifies that identity before
and after enclosing-app signing, and places the product notices in the app. The frozen engine resolver has no system or
sibling fallback. OCR and optional translations use existing bundled asset handling. The DMG script includes the single
app and an Applications link, and refuses missing office and English/Hindi OCR payloads. The engine path and Tesseract
staging directory are build-time inputs, never customer configuration. No native distribution or source packages were signed
for production.

Portable layout/identity tests ran on Linux x86_64, Python 3.12: 5 PASS; two existing portable draft bounds and literal-cell tests PASS. Shell syntax and Python compilation PASS.
These check path resolution, fail-closed identity checks and that embedding does not deep-sign the original engine.
No macOS `codesign`, `hdiutil`, PyInstaller build, installed window, OCR or LibreOfficeKit native run was possible here;
the nested bundle design is unverified until that build and the installed round-trip tests run on an Apple Silicon Mac.

## Self-contained development build on Apple Silicon

On 30 December, applied the consolidated patch on 802f283. All 670 files in the supplied source archive matched the patched tree before the local QA fixes. The follow-up was already present. The legacy development installations remain separate.

Built from the locked environment on one ARM64 development Mac with the pinned LibreOffice, Tesseract English and Hindi data and both translation packs. The original engine signature passed the pinned check after embedding. The ad-hoc signed app passed strict verification after copying it to a new per-user Applications folder without a sibling Engine. Only the engine is vendor-signed. No Developer ID or notarization was used for the suite.

The 510 MiB development DMG passed hdiutil verification and was mounted read-only. The mounted app and nested engine passed signature checks, and the executable and UI matched the installed candidate. SHA-256 of this local build is `b0f36f3863d89718b3570a2501b4ae79498eaa3321f8ba1b53f52a80b5f49193`. Launch Services started the installed candidate with a separate data directory. Use the command above to keep this development profile separate from older installs.

The first two layout failures were caused by the system temporary directory alias. The tests now resolve their fixture roots. The installed smoke command initially failed with the same alias. The checker now creates its default disposable directory under the physical macOS temp root. Explicit paths remain subject to the original restrictions. The installed executable then reported loopback, debug off, 21 UI files, PDF and OCR probes passing and clean shutdown. The checker's nonzero status remains correct because the platform report flags editor hosting, editor isolation, general engine detection, network isolation and secret protection. Keep external files and macro execution restricted.

The targeted Python run passed 27 tests, including synthetic Writer headings and Hindi, XLSX formulas and cached results for all six aggregates, a two-slide presentation, PDF export, merge, preview and reopening, English and Hindi OCR and both translation directions. Translation checks only verify output script, not fluency. Vitest passed 139 tests. The native test process used the installed helper and packaged workers. All 28 steps passed in the instrumented Cocoa source shell using the installed assets and helper. Formula Builder inserted =AVERAGE(A1:A2) into A4 and the grid displayed 21 for inputs 10 and 32. These UI checks are separate from the installed executable smoke check.

```sh
export PYTHONPATH=apps/backend:apps/desktop
export IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Standalone/Innovative Office AI.app"
.venv/bin/python -m unittest -v tests.native.test_mac_workspace tests.native.test_macos_parsers tests.native.test_installed_platform_check tests.native.test_mac_bundle_layout tests.native.test_mac_sheet_formulas tests.native.test_macos_shell
.venv/bin/python scripts/qa/macos_editor_window.py
.venv/bin/python scripts/qa/installed_platform_check.py "$IOAI_TEST_BUNDLE/Contents/MacOS/Innovative Office AI"
```

Windows, Linux, Intel Mac, disconnected clean-machine installation, upgrade and independent security acceptance were not exercised here. Full interactive LibreOffice hosting, commercial redistribution review, signing and notarization remain open.

## Live editor development build on Apple Silicon

On 30 December 2026 the macOS editor gained an interactive LibreOfficeKit session for each
document type. Native WKWebView displays the document tiles and selection, sends pointer and
keyboard input, and hosts the suite toolbar. A private helper owns each document and renders
the result of restricted commands. There is no public UNO listener or external LibreOffice window.

Open Writer, Sheets or Slides from Home. In Writer select text before changing the font.
In Sheets enter values with Apply, drag across a table including the headings and choose Chart.
For the six restricted aggregate formulas use Draft editor and Formula Builder. In Slides
double-click the title or body and use Properties to change the layout. A document stays open
when switching between the three live tabs. Draft editor keeps a separate copy. Close a live
document before opening a different draft of that type in LibreOffice.

Save Office copies and PDFs to new filenames before quitting. There is one live document per
type and no live autosave or recovery. Reopen live export accepts the last six unchanged
Office outputs in the same running application, using only the retained bytes. Closing the
application clears this cache. Draft recovery remains separate. General Office imports, macros,
unrestricted formulas and arbitrary dispatch are unavailable. Keep the existing security gates.
The local sandbox profile and probes require independent review before distribution.

### Local build and launch

Use the already staged headers, vendor engine, translation packs, OCR assets, Python environment
and frontend dependencies described above. Use a fresh build destination and install to an
unused name. The DMG contains the standard filename Innovative Office AI.app.

```sh
export PYTHONPATH=apps/backend:apps/desktop
export IOAI_MAC_DIST="$(mktemp -d /private/tmp/ioai-live.XXXXXX)"
export IOAI_TRANSLATION_MODELS="$HOME/Library/Application Support/InnovativeOfficeAI/translation-models"
(cd apps/frontend && npm run build)
.venv/bin/python scripts/packaging/build_macos_app.py --live-development --english-ocr --hindi-ocr --translation --office --office-engine "$HOME/Applications/Innovative Office AI ARM64/Engine/LibreOffice.app"
bash scripts/packaging/macos_development_dmg.sh "$PWD/build/Innovative-Office-AI-Live-arm64.dmg"
export IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Live.app"
test ! -e "$IOAI_TEST_BUNDLE" && cp -cR "$IOAI_MAC_DIST/Innovative Office AI.app" "$IOAI_TEST_BUNDLE"
codesign --verify --deep --strict "$IOAI_TEST_BUNDLE"
open -n "$HOME/Applications/Innovative Office AI Live.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-Live"
.venv/bin/python -m unittest -v tests.native.test_mac_live
.venv/bin/python scripts/qa/macos_editor_window.py --live
.venv/bin/python scripts/qa/macos_editor_window.py
```

### Local evidence

The instrumented Cocoa source launcher used the installed UI, helper, engine and packaged
image worker with synthetic picker responses. The 19 live steps and DOCX inspection passed,
including English and Hindi text, Arial 22 pt, a table and a generated image. Draft mode passed
32 steps including average, undo and returning to Writer. Native helper tests checked DOCX media,
XLSX chart references and AutoFilter, PPTX duplication and Hindi text, PDF signatures and
reopening all three Office formats. See local reports/live/screens, window.log, draft.log
and native.log. These tests do not measure physical keyboard IME composition, full chart
editing, all filter dialogs or visual parity with the entire desktop LibreOffice toolbar.

The separately installed executable passed --check --isolation with debug off, PDF and OCR
probes and clean shutdown. The installed GUI logged app response 200 and navigation finished.
The development DMG passed hdiutil verify. Its SHA-256 is
`d449cf2ff0589682f620120b0f8f8af8bfe2a2e9011622bf3b9f9b05ec709229`.
Only local ad-hoc signing was used. Independent security acceptance, full workflow and
performance testing, clean-machine installation, Intel testing, distribution review,
Developer ID signing and notarization remain open.

The combined run against the Live installation passed 31 targeted Python tests in 46.552 s
including PDF merge and reopen, OCR in English and Hindi, translation output script checks,
draft formula restrictions and the four live tests. See reports/live/all-native.log.
The frontend suite passed 139 tests across 22 files.

## Live Recovery on Apple Silicon

This later build supersedes the earlier live recovery and reopen limits. It targets the Live
development identity and uses a separate data directory for the local installation.

```sh
open -n "$HOME/Applications/Innovative Office AI Live Recovery.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-Live-Recovery"
export PYTHONPATH=apps/backend:apps/desktop
export IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Live Recovery.app"
IOAI_TEST_KEYCHAIN=1 .venv/bin/python -m unittest -v tests.native.test_mac_checkpoints tests.native.test_mac_live tests.native.test_mac_workspace tests.native.test_macos_parsers tests.native.test_installed_platform_check tests.native.test_mac_bundle_layout tests.native.test_mac_sheet_formulas tests.native.test_macos_shell
.venv/bin/python scripts/qa/macos_editor_window.py --live
```

After a successful edit the live queue requests a recovery copy after four idle seconds,
with a request after fifteen seconds of continuous editing. Actual completion depends on
the queue and engine. In Sheets apply the current cell first. Wait for Autosaved or use
Save recovery copy before closing. Recovery stores up to 20 encrypted live copies per
profile, one per live session. A new session needs a free slot. Remove old copies manually.
Closing or discarding a tab retains its last checkpoint. Restoring creates an untitled
document. Save As remains necessary for a normal Office file. Edits since the last
completed checkpoint can be lost on quit or failure.

The recovery key belongs to a dedicated local Keychain service. AES-GCM binds each copy
to its private path including document type and opaque ID. Changing profiles or moving
the directory can make recovery unavailable. An encrypted index remembers fingerprints
of up to 100 distinct live exports. Close the current live document and choose Reopen
live export in the draft editor to select a matching file. The previous build did not
issue these receipts. A missing receipt, different content or failed protected validation
blocks cross-session reopening. The recovered bytes or exact matching export are checked
in a restricted validator worker with macros prohibited before the in-memory bytes are
sent to the live helper. This does not provide general customer file access. Independent
review, rollback protection, real crash tests, retention policy and Keychain behavior
after signing and upgrades remain outstanding. ADR 0003 and macro addendum gates remain.

The installed app reported successful WebKit navigation. The instrumented source launcher
used its assets, worker and helper with synthetic pickers and a disposable Keychain service.
26 UI steps plus exported DOCX inspection passed, including automatic save, close and
restore of a formatted document with a table and image. A separate two-process check
wrote and reopened synthetic DOCX, XLSX and PPTX checkpoints and verified receipt matches.
37 native tests and 139 frontend tests passed. Evidence is in reports/live2 and the
WKWebView snapshots in reports/live/screens. The expanded formatting group includes
text position, paragraph spacing, indentation, page break, cell formatting and object
ordering. Individual command output and full Windows parity remain unverified.

## Studio toolbar on Apple Silicon

The comparison target is the command list in apps/frontend/src/components/editor.tsx
and the three Windows screenshots. Studio adds the following Mac commands to LiveOffice.

- Writer supports paragraph styles, A4, A5 and Letter portrait paper presets, Find next
  and Replace all. Page navigation uses the engine's first page dimensions.
- Sheets uses Calc-specific left, centre and right alignment. Find and replace works with
  restricted replacements. Sheet replacement strings allow letters A–Z, digits, spaces
  and underscore in the UI. Use Command F to open search in either editor.
- Slides supports Move up, Move down, numbered list and an in-window presentation.
  Use F5 or Present, arrow keys to navigate, and Escape to exit. It displays slide images.
  Animations, transitions and presenter tools remain open.
- Print or Command P queues the engine-generated PDF for a macOS print panel. The
  app only requests the panel. There is no confirmation of printer output in the UI.

The local executable launched with its own profile. To run the installed candidate and
the synthetic checks separately use the following commands.

```sh
open -n "$HOME/Applications/Innovative Office AI Studio.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-Studio"
export PYTHONPATH=apps/backend:apps/desktop IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Studio.app"
.venv/bin/python -m unittest -v tests.native.test_mac_live
.venv/bin/python scripts/qa/macos_editor_window.py --live
```

The first native probe applied a heading and replaced text but left Letter paper and
general cell alignment unchanged. After correcting the property names and Calc commands,
the output checks verified A5 page dimensions, Heading 1, replacement text, each horizontal
alignment and reordered slides inside the exported Office packages. Eight helper tests
passed. A separate PDFKit check confirmed a print operation requiring user confirmation.
No print job was sent. The frontend build, lint and 139 tests passed. Lint and frontend tests ran again after the CSS adjustment. The first Cocoa run passed its scripted steps but the toolbar was
vertically compressed. Studio reserves space for the rows and checks expanded visibility
in the 1220 by 775 test window. Evidence is in reports/ribbon and reports/live/screens.

Full Windows visual and functional parity remains open. The Windows engine's own menu
bar, icon strips, side panels, complete style and page dialogs, advanced search options,
mixed page formats and physical printing still require work or acceptance. Keep the
existing import, macro and release restrictions. The ad-hoc development build is ARM64.

The Studio run passed 33 Cocoa interactions and a DOCX content check with synthetic
picker responses. The instrumented shell used the installed assets and helper.
The installed app separately returned 200 and completed WebKit navigation. The offline
development DMG passed hdiutil verify with SHA-256
`401cdf8278181371951d1761c79d1a8e67cb3bc08d8faca413a1dba9beca23e6`.

## Ribbon and desktop drawer

Use the top-left menu button to hide the pinned dashboard or open the overlay. The editor
defaults to the overlay so that documents have more room. Escape closes the open drawer.
Pin dashboard docks it to the left. Shift Command B toggles the dashboard. Pinning applies
to the current run.

The live ribbon changes with the document type. Use left and right arrows on a focused
tab to switch tabs. The chevron folds the command area. File contains Draft editor,
manual checkpoint, Office and PDF exports, Print and Close document. Writer has a style
gallery and paper presets. Sheets includes Data and the entry bar. Slides includes
Layout, Slide Show and the properties panel. The top bar contains per-document AutoSave,
Save as, Undo and Redo. Turning AutoSave off cancels its pending timer and retains previous
copies. A checkpoint already sent can finish. Turning it on schedules a copy of dirty work.
Use Apply to commit an unfinished cell before leaving. AutoSave starts on for each new session.

The ribbon clipboard uses fixed LibreOffice commands inside the current document helper.
Use Command V to paste plain text from macOS. Each document has a separate process.
The font and style controls show the last choice made through the ribbon. Selection-driven
format readback is open. This build retains the existing local export, recovery and
macro restrictions. It does not include cloud sharing, third-party add-ins, comments,
mail merge, recording, animation authoring or arbitrary external-link formulas.

```sh
open -n "$HOME/Applications/Innovative Office AI Ribbon/Innovative Office AI.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-Ribbon-Desktop"
export PYTHONPATH=apps/backend:apps/desktop IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Ribbon/Innovative Office AI.app"
.venv/bin/python scripts/qa/macos_editor_window.py --live
.venv/bin/python -m unittest -v tests.native.test_mac_live
(cd apps/frontend && npm run build && npm run lint && npm test)
```

The final Cocoa run with the installed resources, helper and a synthetic picker passed
50 UI steps including Shift Command B leaving the document clean, dashboard pinning,
AutoSave switching, gallery and zoom navigation, file recovery, cell input, slide shows
and fitting three open document tabs at 1220 × 775. The additional DOCX inspection
confirmed saved formatting, text, table and embedded media. The installed executable
launched separately and completed navigation. Local evidence is in reports/tabs,
including final-window.log, screens, native.log, vitest-final.log and dmg-final.log.
The final ARM64 development image Innovative-Office-AI-Ribbon-Desktop-arm64.dmg passed
hdiutil verification. SHA-256 is
`e652f8ce3e2eb17951fd57716106c476ddf3d7dfec89f7a3dbabd0d340ca698b`.

## Worksheet tabs and selection feedback

30 December 2026. The ARM64 development build includes a matching native helper and parent.
Upgrade them together because the tile protocol now includes a length-delimited selection block.
The helper forwards fixed formatting fields and the selected cell through the private pipes.
The UI refreshes delayed feedback after 650 ms of inactivity and drops stale responses.

Use **+** beside Sheet1 to append a named sheet. The editor accepts up to 30 sheets.
Names use 1–31 English or Devanagari characters, digits, spaces, underscores or hyphens.
Use Insert for rows and columns. The entry bar reflects the selected cell. General formula
input remains restricted. Sheet rename, reordering and deletion are outside this build.
Existing restrictions on imports and macros remain active.

```sh
open -n "$HOME/Applications/Innovative Office AI Worksheets.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-Worksheets"
export PYTHONPATH=apps/backend:apps/desktop IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Worksheets.app"
unset IOAI_TEST_HELPER
.venv/bin/python scripts/qa/macos_editor_window.py --live
IOAI_TEST_KEYCHAIN=1 .venv/bin/python -m unittest -v tests.native.test_mac_live tests.native.test_mac_checkpoints tests.native.test_mac_workspace tests.native.test_macos_parsers tests.native.test_installed_platform_check tests.native.test_mac_bundle_layout tests.native.test_mac_sheet_formulas tests.native.test_macos_shell
```

Local evidence under ignored reports/selection includes screens/size.png, screens/sheet-value.png,
window.log, native.log and limits.log. The QA harness drives WKWebView with synthetic input and
temporary file picks. The native tests inspect XLSX contents, render a reopened document and
check PDF output. Physical keyboard and IME acceptance remain open.

The local development image build/Innovative-Office-AI-Worksheets-arm64.dmg passed hdiutil
verification. Its SHA-256 is `e5332758184a3b54e3678d47960de532a435f8026e467da78ce7da0ad1e949fe`.
The app is ad hoc signed. Developer ID signing, notarization and clean-machine testing remain open.

Local results for this build were 145 frontend tests, 45 native regression tests and two
additional input and protocol tests passing. The run using installed assets and helper
passed 60 WKWebView steps and two file inspections (installed-window.log).

## Native window and dashboard navigation

The Apple Silicon launcher now sizes the window after PyWebView attaches WKWebView.
Cocoa converts the 520 × 560 point content minimum to a frame minimum using the actual
window style. The first frame is constrained to the visible screen. The app loads
independently of optional sizing failures. The screen fitting tests use mock screen
coordinates, including an external display to the left of the primary display.

Use Shift Command B to hide the pinned sidebar or toggle the dashboard drawer.
Opening the drawer focuses the active link. Arrow Up and Arrow Down wrap between
links. Home and End jump to the first and last links. Compact windows keep drawer
labels and Pin dashboard visible. The pinned rail still uses icons at narrow widths.

Earlier checks exposed two issues. Before navigation completes, WKWebView has no
window in this PyWebView version. Also, a frame minimum of 520 × 560 left a content
height of 528 on the test Mac. The corrected implementation uses the post-navigation
delegate and frameRectForContentRect. A requested 1220 × 775 viewport was constrained
to 1220 × 752 on the test screen. The repeatable wide test uses 1220 × 700.

```sh
open -n "$HOME/Applications/Innovative Office AI Desktop Nav.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-DesktopNav"
export PYTHONPATH=apps/backend:apps/desktop IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Desktop Nav.app"
unset IOAI_TEST_HELPER
.venv/bin/python -m unittest -v tests.native.test_macos_shell
.venv/bin/python scripts/qa/macos_editor_window.py --live
(cd apps/frontend && npm run build && npm run lint && npm test)
```

The final harness used the installed assets and helper, synthetic input and test pickers.
All 72 checks passed including the native minimum, keyboard navigation, foreground drawer
hit testing, saved DOCX formatting and XLSX content. A separate launch of the executable
completed app navigation. Local evidence is under reports/desktop in ready.log, ready-shell.log,
vitest.log, screens/small-drawer.png and screens/wide-drawer.png. The eight shell tests
and 145 frontend tests passed. The foreground check supersedes an obscured background
snapshot. Physical displays, VoiceOver, real file pickers and system quit with unsaved
changes still require acceptance.

The ad hoc signed Apple Silicon development image build/Innovative-Office-AI-Desktop-Nav-arm64.dmg
passed hdiutil verification. SHA-256 is `6d07e86953dc84c3df6457ed959ad776ca9edf28075f57d70def755222a179fd`.

## Offline Tools acceptance on Apple Silicon

The Offline Tools development app has a separate profile. Previous profiles and their
path-bound recovery copies stay with the corresponding installations. Keep the original
app until you have exported any work you need. No settings or vault migration is implied.

```sh
open -n "$HOME/Applications/Innovative Office AI Offline Tools.app" --args --data-dir "$HOME/Library/Application Support/InnovativeOfficeAI-OfflineTools"
export PYTHONPATH=apps/backend:apps/desktop IOAI_TEST_BUNDLE="$HOME/Applications/Innovative Office AI Offline Tools.app"
unset IOAI_TEST_HELPER
.venv/bin/python scripts/qa/macos_editor_window.py --offline
.venv/bin/python scripts/qa/macos_editor_window.py --live
IOAI_TEST_KEYCHAIN=1 .venv/bin/python -m unittest -v tests.native.test_mac_checkpoints tests.native.test_macos_parsers tests.native.test_installed_platform_check tests.native.test_mac_bundle_layout
(cd apps/frontend && npm run lint && npm test && npm run build)
bash scripts/qa/macos_dmg_cycle.sh "$PWD/build/Innovative-Office-AI-Offline-Tools-arm64.dmg" "$HOME/Applications/Innovative Office AI Desktop Nav.app"
```

Run `.venv/bin/python scripts/qa/macos_packaged_tests.py` with the same exports in a
checkout outside personal folders with test dependencies available. Keep the test folder
guard active. The Mac fixture routes synthetic images to the protected service.
The plain worker case checks refusal when isolation is unavailable. The missing-pack
test selects an empty directory explicitly. Earlier source-only runs lacked bundled
workers and OCR files. The shared fixtures originally referenced a Windows font and
a process runner that refuses macOS. The corrected packaged run passed all 51 cases.

| Area | Evidence on this Mac | Limits |
| --- | --- | --- |
| OCR | English PNG and JPEG each matched the same clean 133-character sample. Hindi recognition, scanned PDF selection, ordering, columns, editing, restoration and TXT, XLSX and DOCX exports passed. | No general accuracy claim for phone images, handwriting or complex tables. Multiple separate file batching remains open. |
| Translation | Both directions, line breaks, numbers, cancellation, missing and substituted packs, edited number warning and TXT and DOCX exports exercised. | Text input only. Independent bilingual review and a disconnected-machine run remain open. |
| Locker | Single-file round trip matched the input bytes. Incorrect password, tampering, output collisions, vault locking and redaction tests passed. | Independent review outstanding. |
| Recovery | The 20-copy limit, simulated flush failure and process exit during replacement preserved the last completed copy. A separate abrupt exit after writing a Hindi DOCX allowed authenticated retrieval and packaged validation. | No claim for power loss, edits before a checkpoint, uncommitted cells or Keychain migration. |
| DMG | Read-only mount, copied ARM64 executable checks after detach, Desktop Nav to Offline Tools profile reuse and removal with marker retained. | Same Mac, disposable folders and headless checks. Clean hardware, Developer ID, notarization and redistribution review remain open. |

Local logs in reports/offline include platform.log, final-native.log, final-tests.log,
window.log, live/window.log, cycle.log and dmg.log. Cocoa uses the source launcher
with the installed UI and workers, temporary documents and injected picker answers.
The standalone executable also launched and completed WebKit navigation.
The ad hoc signed image was built with IOAI_REQUIRE_TRANSLATION=1 and passed hdiutil
verification. SHA-256 is `9cc05c5578131875c7387485f60173a0b6f4b5547e88d0d4003731a0bd20aa12`.
