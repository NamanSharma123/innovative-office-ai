# Platform audit (2026-12-18): what is shared, what is Windows-only

Cause of the macOS report: `python -m ioai_launcher` printed "only implemented for Windows" because the window layer
(pywebview on **WebView2** through pythonnet) and every security adapter exist for Windows only. That is an incomplete
implementation of the contract's Windows, Ubuntu/Debian and macOS (Intel and Apple Silicon) targets, not a new feature.
`python -m ioai_launcher --platform-report` now prints the truth for the current machine (module `core/platform_support.py`).
"Available" below means code exists; nothing outside Windows has been run natively by this project.

## Shared (no platform code; reusable everywhere)
React/TypeScript UI and its tests; Django/DRF API, OpenAPI contract, jobs, SQLite storage and migrations; Waitress
loopback server and per-launch bearer token; validators for DOCX/XLSX/PPTX/ODF; python-docx, pypdf, pypdfium2, OCR
orchestration, translation (CTranslate2), locker format, formulas, templates, licensing and signed-update **verification**
(`cryptography`), logging with redaction, metrics, memory budget (psutil), the editor agent's command table and protocol
(`engine/editor_agent.py`: standard library plus UNO, fixed allowlist, B22), the editor host *interface* (`engine/embed/host.py`).

## Platform-specific today
| Area | Where | Windows | macOS | Linux | What a port must provide |
|---|---|---|---|---|---|
| Desktop window | `ioai_launcher/shell.py`, `__main__.py` | pywebview + WebView2 (WinForms via pythonnet) | none | none | pywebview with `cocoa` (WKWebView) / `gtk` (WebKitGTK) backends, same guards |
| Credential delivery to the page | `shell.py` (WebResourceRequested hook), `webview_policy.py` | request headers injected natively | **no equivalent** (WKWebView cannot add headers to subresource requests) | WebKitGTK has `WebKitWebContext` hooks, different API | One mechanism for all platforms: ADR 0010 proposes a single-use bootstrap code exchanged for an HttpOnly SameSite=Strict cookie |
| Navigation/permission guards | `shell.py` | WebView2 settings and events | none | none | WKNavigationDelegate / WebKitGTK decide-policy equivalents; fail closed like Windows |
| Embedded editor window | `engine/embed/windows.py`, `host.py` | Win32 reparenting of `soffice.bin` window | **not possible** (no supported cross-process window embedding) | X11 possible, Wayland not | Decision in ADR 0010 (LibreOfficeKit-based adapter is the candidate) |
| Editor process isolation | `engine/isolation.py` | restricted token, job object | none | none | macOS App Sandbox profile / Linux namespaces + seccomp (bubblewrap) |
| Editor pipes to the agent | `engine/embed/agent.py` | anonymous pipe handles (msvcrt, duplicated handles) | POSIX pipes/socketpair (simpler) | same | adapter behind the existing `EditorAgent` |
| Network isolation of the editor | `engine/netguard.py`, `protection_setup.py`, `security/IoaiEngineFirewall.ps1` | program-specific Windows Firewall rules | none | none | macOS: sandbox profile denying network; Linux: network namespace or seccomp. Never assume the Windows rules apply |
| Parser sandbox (PDF, OCR, pictures) | `jobs/appcontainer.py`, `process_runner.py`, `parser_boundary.py` | AppContainer | none: files refused (fail closed) | none: files refused | sandbox-exec profile / bubblewrap; until then user files stay refused |
| Engine detection | `engine/detect.py` | registry + Program Files | none | none | `/Applications/...` bundle path, `/opt` or distro package path, signature/hash checks |
| Private storage and ACL checks | `core/private_dirs.py`, `core/trusted_path.py` | SDDL ACL | POSIX 0700 + owner (exists, untested) | same (untested) | tests on real macOS/Linux; `trusted_path` (protected program folder) returns False off Windows |
| Secrets at rest | `core/dpapi.py` | DPAPI | none | none | Keychain / Secret Service adapter |
| Atomic writes | `core/atomic.py` | `os.name == "nt"` branch | POSIX branch exists | same | tests |
| Data folders | `ioai_launcher/app_dirs.py` | `%LOCALAPPDATA%` | `~/Library/Application Support` (written, untested) | XDG (written, untested) | tests |
| Process tree and shutdown | `ioai_launcher/process_group.py` | Job object | none (`else` branch only) | none | process groups / `killpg`, orphan test |
| Updates | `core/update_install.py` | frozen Windows install | none | none | per-platform applier, signature verification is shared |
| Packaging | `scripts/packaging/**` | zip + PowerShell setup, PyInstaller | none | none | per contract P6: native runner per OS and architecture; signing/notarization is a build-time online action |
| Python native wheels | `requirements/runtime.lock` | pinned | pyobjc pins present (pywebview) | PyGObject/WebKitGTK system packages | hash-pinned locks per platform/architecture |

## Dependency facts to verify on the real platforms (not assumed)
ctranslate2 4.9.2, numpy 2.5.5, pypdfium2, sentencepiece wheels for macOS arm64/x86_64 and manylinux; Python 3.14 builds;
pywebview 6.2.1 `cocoa` backend's guard hooks (the Windows guards patch `webview.platforms.edgechromium` internals);
LibreOffice 26.8.x availability and redistribution terms per platform (a separate engine pack per platform).

## Conclusions
1. Business logic and UI are shared. The gap is three adapters per platform: **window + credential**, **editor host**, **isolation** (process, network, parser). None exists outside Windows.
2. The embedded-editor approach cannot be ported as is (see ADR 0010). That is the critical-path decision.
3. Until each adapter exists and passes native installed acceptance, other platforms stay "not supported", and untrusted files are refused there.
