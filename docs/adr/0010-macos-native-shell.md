# ADR 0010 — macOS native shell and compatibility boundary

Status: **Native shell implemented and exercised on one Apple Silicon Mac; parser/editor/security acceptance remains incomplete.** 2026-12-18.

Baseline: `origin/main` at `e4497fbcd205ee2e56d8a969ab4b87ae2e3dcd16`; local branch `feature/macos-native` starts from that same clean commit. No macOS branch or open macOS PR existed when work began.

## Native shell

- Keep Python, Django/DRF, Waitress, React/TypeScript/Vite/Tailwind, PyWebView, SQLite and LibreOffice. The macOS UI uses PyWebView's Cocoa/WebKit backend; it opens an app-owned window, never Safari or Chrome.
- PyWebView 6.2.1 classifies every non-HTTP URL as a local file URL and rewrites it to its bundled file server. Passing `ioaiapp://app/app` to `create_window` therefore became `http://127.0.0.1:<port>/app`, returning `404 File does not exist` before WebKit requested the app. Create the Cocoa window with no URL, then load `ioaiapp://app/app` directly into its `WKWebView` on Cocoa's main thread after the native window is shown.
- Load the application at `ioaiapp://app/app` using a registered `WKURLSchemeHandler`. Its native Python relay serves only the root document, the compiled `/assets/` bundle, and `/api/v1/` resources to the current launch's `127.0.0.1` Waitress server. Hash routes are allowed only for the fixed set of React route IDs; the fragment is never forwarded to the backend. This is needed because React navigation uses `#/settings`, `#/pdf`, etc.
- PyWebView 6.2.1 reports `request_sent` for only the main document on macOS. It cannot supply the bearer header for API subresources. The scheme handler adds the token only for API calls, sets the expected loopback Host/Origin, strips caller authorization/cookie headers, strips `Set-Cookie`, refuses redirects, and never puts the token in JavaScript, cookies or URLs.
- `WKAppBoundDomains` contains only `ioaiapp:`; `limitsNavigationsToAppBoundDomains` is enabled. Cocoa navigation is restricted to the app root and fixed client-side route fragments; new windows, downloads, external navigation and the JavaScript-to-Python bridge are disabled. PyWebView's broad ATS exception is reset to `NSAllowsArbitraryLoads = false`. This preserves App-Bound protection and does not broadly weaken ATS.
- API credentials remain in the Python process. The scheme relay injects the launch bearer only on API calls, rejects redirects, strips caller authorization/cookie headers and strips `Set-Cookie`. No credential is placed in JavaScript, URLs, or cookies. This is the current native transport; the owner's proposed cross-platform single-use bootstrap/HttpOnly cookie contract has not yet been merged or implemented here.
- Cocoa resizing and actual route rendering are verified. Clipboard, keyboard/menu lifecycle and a successful native file selection remain unverified.

## Per-user paths

Use Foundation's user-domain Application Support, Caches and Library search paths so sandboxed builds resolve inside their app container. Logs live below `Library/Logs/InnovativeOfficeAI`; temporary files are in the app cache. POSIX log files are created with mode `0600`; private directories use mode `0700`. `IOAI_DATA_DIR` remains a local override and cloud-sync roots must be refused.

## Security gates and decisions still open

| Area | Finding | Required before customer files or release |
|---|---|---|
| App sandbox | The ad-hoc signed development `.app` is not sandboxed or notarized. Application Support and selected-file access must be exercised in a sandboxed bundle. | Implement and test container paths, NSOpenPanel access, copy-in/copy-out and sandboxed helpers. |
| Network | The native scheme relay targets loopback; Python's socket APIs are not OS-filtered by this slice. | Decide the supported macOS enforcement boundary, then capture DNS/TCP/UDP for the parent and every child with synthetic data. |
| Child processes | Windows Job Objects/AppContainer do not exist on this host. POSIX process groups alone are lifetime management, not hostile-parser isolation. | Build a signed, least-privilege helper/XPC design with measured memory/time/process limits. Until then parser and editor file operations stay gated. |
| UNO | Windows `HWND` host/re-parenting cannot be reused. No LibreOffice ARM64 installation is present, so no real macOS editor test has run. | Test the exact supported native LibreOffice build and decide between a platform-native host adapter and LibreOfficeKit rendering. Separate LibreOffice windows do not count as embedded editing. |
| Models/native engines | The native window renders, but OCR and PDF processing report that the protected parser area did not pass its runtime check. Tesseract and translation packs are absent. | Approve/install only the needed ARM64 payloads and complete protected-helper acceptance before enabling operations on customer files. |

LibreOfficeKit tiled rendering is the most direct candidate if macOS cannot host LibreOffice's native editor surface in the application window. It would require a renderer/toolbar/dialog adapter and a real arm64 feasibility test; no decision or compatibility claim is made in this ADR.

### LibreOfficeKit spike (source/API only; actual LOK payload not installed)

- The current official API docs describe C/C++ integration and say the stable surface covers conversion; tiled rendering is explicitly experimental and requires `LOK_USE_UNSTABLE_API`. The same docs describe basic tiled editing through input events and callbacks, so it is technically plausible as an editor core, but the client must provide view, input, cursor/selection overlays, dialogs, save flow and document lifecycle.
- No macOS arm64 LOK binary, development headers, Writer/Calc/Impress rendering, English/Hindi edit, DOCX save/reopen, memory or performance test was performed. This machine has no LibreOffice.app/soffice or installed LOK SDK, and the full Xcode toolchain needed to build LibreOffice is absent. The official core build baseline is macOS 14 plus Xcode 16.2 or later; the user-approved spike did not authorize a large LibreOffice/source/toolchain download.
- LibreOffice publishes Apple Silicon builds, but embedding/distributing the runtime requires a separate dependency/license inventory: the official licensing page identifies MPL 2.0 as its main license and notes many version-specific third-party licenses. Keep the existing Windows editor unchanged. Do not claim Writer, Calc or Impress support until an in-window editing/save/reopen acceptance on the actual macOS ARM64 payload passes.
- Primary references: [LibreOfficeKit API](https://docs.libreoffice.org/libreofficekit.html), [LibreOffice core build baseline](https://github.com/LibreOffice/core), [LibreOffice licenses](https://www.libreoffice.org/licenses/), and [Apple Silicon download instructions](https://www.libreoffice.org/installation-instructions/).

## Evidence so far

- Built and launched the ad-hoc signed Apple Silicon bundle on Python 3.14.10 ARM64. `webkit_configured status=7` confirms App-Bound restrictions, scheme registration and domain configuration. Logs show native `ioaiapp` navigation, page commit/finish and app/assets/API responses with status 200.
- Captured the native Home, Settings, Diagnostics, PDF Studio, OCR, Translator, Secure Locker and deterministic Formula Builder screens under `reports/macos-native/`. The formula builder returned `=SUM(B2:B50)` with AI unavailable. Diagnostics showed 150 MB application RSS, 0 helper programs, and CPU unavailable; a separate two-second process sample showed 126.4 MiB RSS and 1.2% CPU for the app process (not the separate WebKit process).
- PDF and OCR screens rendered but refuse file processing because the protected parser-area check failed. Translation reports its optional files are not installed. Secure Locker's native open panel rendered, but no file was selected, so lock/unlock and save/reopen remain unverified. No synthetic customer-like document was processed.
- `PYTHONPATH=apps/backend:apps/desktop .venv/bin/python -m unittest tests.native.test_macos_shell -v`: 6 tests passed, including fixed-route fragment allowance and rejection checks. `pytest` is not installed in this macOS runtime environment; a pytest invocation was not completed.
- The native app exited with status 0 after closing its native windows; loopback port 54421 refused a connection afterward. No external browser was launched. No packet capture was performed.
- LibreOffice/LibreOfficeKit is not installed and no native LOK rendering/edit/save/reopen demo was run. The approved feasibility spike is limited to source/API/licensing research until the owner approves the substantial ARM64 LibreOffice payload/build prerequisites.
- The feature branch starts at local `a536c37`; the reported owner baseline `3e3409d` is not present in local refs or the configured public origin.

## 2026-12-18 follow-up on Apple Silicon

This run supersedes the earlier PDF, OCR and LibreOfficeKit findings above. The development parser uses a deny-by-default macOS sandbox profile with a read-only runtime, private staging and a single worker. The real canary must confirm outside read/list/write denial, network denial, symlink denial, child and self-spawn denial, library loading and local writes. Errors fail closed. RSS is sampled by the supervisor. This is a development profile using a private, OS-dependent sandbox interface. Production still needs a supported signed helper boundary, resource-limit review, adversarial testing, offline packet capture and distribution review. Use synthetic inputs only.

Build and test with the installed Apple Silicon Tesseract 5.5.3 payload and English data pinned by the build script.

```sh
npm --prefix apps/frontend run build
export PYTHONPATH=apps/backend:apps/desktop
.venv/bin/python scripts/packaging/build_macos_app.py --english-ocr
export IOAI_TEST_BUNDLE="$PWD/build/macos-dist/Innovative Office AI.app"
.venv/bin/python -m unittest tests.native.test_macos_parsers tests.native.test_macos_shell -v
IOAI_DATA_DIR="$PWD/build/native-restart-check" "$IOAI_TEST_BUNDLE/Contents/MacOS/Innovative Office AI" --check --isolation
```

The owner-approved developer spike uses the official notarized LibreOffice 26.8.3 ARM64 DMG, SHA-256 `66524a2350123ab7dfd48c76be86f3e8e371fb2e2acb606cd0e734e9aa455454`. Keep it outside the app. Use the matching LibreOfficeKit.h and LibreOfficeKitTypes.h from upstream build `082986e0cae7a351ff1aec9515dba3c453aec5c0` under build/lo-test/include/LibreOfficeKit. Reproduce with the verified local DMG and headers.

```sh
mkdir -p build/lo-test/bin build/lo-test/volume
hdiutil attach -readonly -nobrowse -mountpoint "$PWD/build/lo-test/volume" build/lo-test/LibreOffice.dmg
clang++ -std=c++17 -Ibuild/lo-test/include scripts/dev/macos_lok_probe.cpp -o build/lo-test/bin/probe
IOAI_DATA_DIR="$PWD/.ioai-native-testdata" PYTHONPATH=apps/backend:apps/desktop .venv/bin/python scripts/dev/macos_lok_demo.py
hdiutil detach "$PWD/build/lo-test/volume"
```

The sandboxed helper loaded libmergedlo.dylib, pasted English and Hindi through the experimental C API, saved and reopened DOCX, opened XLSX and exported ODP to PPTX before reopening. The Cocoa test panel shows a crop of each rendered tile. Independent DOCX text validation passed. This is a scripted test with read-only snapshots. Interactive keyboard, selection, caret, undo, save controls, customer-file isolation and redistribution are open. The screenshot run used 4.62 seconds wall time and 248004608 bytes maximum RSS across the helper workload. Spell-service access was denied. Earlier failures included missing private temp storage, an unreadable helper bundle directory and a flat presentation detected as text. No system installation was performed.
