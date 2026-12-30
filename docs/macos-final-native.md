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
