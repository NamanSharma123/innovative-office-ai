# ADR 0010 — macOS native shell and compatibility boundary

Status: **Proposed; launcher slice implemented, native run and security acceptance NOT RUN.** 2026-12-18.

Baseline: `origin/main` at `e4497fbcd205ee2e56d8a969ab4b87ae2e3dcd16`; local branch `feature/macos-native` starts from that same clean commit. No macOS branch or open macOS PR existed when work began.

## Native shell

- Keep Python, Django/DRF, Waitress, React/TypeScript/Vite/Tailwind, PyWebView, SQLite and LibreOffice. The macOS UI uses PyWebView's Cocoa/WebKit backend; it opens an app-owned window, never Safari or Chrome.
- Load the application at `ioaiapp://app/` using a registered `WKURLSchemeHandler`. Its native Python relay serves only `/`, the compiled `/assets/` bundle, and `/api/v1/` resources to the current launch's `127.0.0.1` Waitress server.
- PyWebView 6.2.1 reports `request_sent` for only the main document on macOS. It cannot supply the bearer header for API subresources. The scheme handler adds the token only for API calls, sets the expected loopback Host/Origin, strips caller authorization/cookie headers, strips `Set-Cookie`, refuses redirects, and never puts the token in JavaScript, cookies or URLs.
- Cocoa navigation is restricted to the app root; new windows, downloads, external navigation and the JavaScript-to-Python bridge are disabled. PyWebView's broad ATS exception is reset after importing its Cocoa backend. Runtime packet capture is still required; these controls do not prove zero external traffic.
- Native resizing, focus, standard keyboard/menu commands, clipboard and file dialogs rely on Cocoa/PyWebView. They have not been exercised in the real window yet.

## Per-user paths

Use Foundation's user-domain Application Support, Caches and Library search paths so sandboxed builds resolve inside their app container. Logs live below `Library/Logs/InnovativeOfficeAI`; temporary files are in the app cache. POSIX log files are created with mode `0600`; private directories use mode `0700`. `IOAI_DATA_DIR` remains a local override and cloud-sync roots must be refused.

## Security gates and decisions still open

| Area | Finding | Required before customer files or release |
|---|---|---|
| App sandbox | No signed `.app`, entitlements or helper targets exist. Application Support and selected-file access must be exercised in a sandboxed bundle. | Implement and test container paths, NSOpenPanel access, copy-in/copy-out and sandboxed helpers. |
| Network | The native scheme relay targets loopback; Python's socket APIs are not OS-filtered by this slice. | Decide the supported macOS enforcement boundary, then capture DNS/TCP/UDP for the parent and every child with synthetic data. |
| Child processes | Windows Job Objects/AppContainer do not exist on this host. POSIX process groups alone are lifetime management, not hostile-parser isolation. | Build a signed, least-privilege helper/XPC design with measured memory/time/process limits. Until then parser and editor file operations stay gated. |
| UNO | Windows `HWND` host/re-parenting cannot be reused. No LibreOffice ARM64 installation is present, so no real macOS editor test has run. | Test the exact supported native LibreOffice build and decide between a platform-native host adapter and LibreOfficeKit rendering. Separate LibreOffice windows do not count as embedded editing. |
| Models/native engines | PyObjC, Tesseract, LibreOffice, translation packs and a pinned Python runtime are absent here. | Obtain install approval for each required payload, verify ARM64 wheels and licenses, then run synthetic acceptance fixtures. |

LibreOfficeKit tiled rendering is the most direct candidate if macOS cannot host LibreOffice's native editor surface in the application window. It would require a renderer/toolbar/dialog adapter and a real arm64 feasibility test; no decision or compatibility claim is made in this ADR.

## Evidence so far

- `PYTHONPATH=apps/backend:apps/desktop python3.14 -m unittest discover -s tests/native -p 'test_macos_shell.py' -v`: 5 policy/transport tests passed. These use an injected HTTP fake; no real socket or WebKit request was exercised.
- `python3.14 -m compileall -q ...`: changed Python modules compiled on the available Python 3.14.2. This is below the repository's pinned Python 3.14.10 and is not runtime acceptance.
- A real local socket bind is blocked by the execution sandbox; no elevated bind was requested.
- Native launch, offline packet capture, PDF/OCR/translation/editor acceptance, screenshots, resource measurements, ARM64 packaging, signing and notarization: **NOT RUN**.
