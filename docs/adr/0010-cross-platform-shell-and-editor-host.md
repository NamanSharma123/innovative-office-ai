# ADR 0010: Cross-platform window, credential delivery and editor host (DRAFT, needs owner and security decisions)

Status: D1 **APPROVED by the owner 2026-12-18 and implemented server side** (`core/runtime.py`, `core/views.launch`, middleware; tests TEST-SEC-30..; no shell calls it yet). D2: owner approved a **time-boxed LibreOfficeKit feasibility spike only** (`docs/archive/LOK-FEASIBILITY.md`). D3 proposed. The capability table is `core/platform_support.py`. Contract: Windows,
Ubuntu/Debian and macOS (Intel, Apple Silicon); no Electron, Tauri or Rust; editing inside the application window.

## Problem
Three Windows mechanisms have no direct equivalent: (1) the launch token is added to API requests by a WebView2 hook so it
never enters JavaScript; (2) the real LibreOffice window is reparented into the application window; (3) Windows Firewall,
restricted token and AppContainer isolate the editor and parsers.

## D1. Credential delivery (all platforms, one mechanism): PROPOSED
The native shell opens `http://127.0.0.1:<port>/launch?code=<single-use code>`. The server verifies the code (random, 128 bit,
valid once, 30 s), answers with `Set-Cookie: ioai=<session>; HttpOnly; SameSite=Strict; Path=/api; Secure not applicable on
loopback http` and redirects to `/`. API calls then carry the cookie; mutating calls also need a custom header
(`X-IOAI-Request: 1`) that a cross-site form cannot send, plus the existing Host and Origin checks. The token never reaches
JavaScript (HttpOnly) and never appears in a URL after the redirect. Security review needed: CSRF, DNS rebinding (Host check
stays), other local users and processes reading the cookie jar of the web view profile (profile folder is private, as now),
and the existing test "token stays in memory" must be rewritten to "no credential readable by script". Windows may keep the
header hook until the cookie path passes review, but one mechanism across platforms is preferred (less code, same tests).

## D2. Editor host: OPEN DECISION (owner)
Neither macOS nor Wayland allows embedding another process's native window. Options:
- **A. LibreOfficeKit (LOK) adapter** (recommended spike): LibreOffice renders document tiles in-process or in a helper
  process; the application draws tiles into the web view canvas and forwards input events through the existing fixed command
  allowlist. Same approach on all platforms (including Windows later), fully inside the application window, no foreign window.
  Cost: large (tile rendering, input, selection, IME, toolbars are ours); fidelity and Hindi input must be proven; LOK
  packaging per platform; MPL-2.0 licence fits. Needs a two-week spike with measured gate: type English and Hindi, save DOCX.
- B. Windows reparenting kept for Windows only, plus X11 reparenting on Linux, macOS unsupported: does not meet the contract.
- C. A separate LibreOffice window on macOS/Linux: forbidden by the contract as a completed product ("do not substitute").
- D. A local LibreOffice Online-style server (Collabora Online Development Edition): loopback web UI inside the view; heavy,
  separate component, separate licence and support terms, memory cost on 8 GB.
Recommendation: A for macOS and Linux; keep the working Windows implementation until A matches it, then decide on Windows.

## D3. Isolation per platform
macOS: App Sandbox profile via `sandbox-exec`-style profile or XPC helper, network denied by profile; Linux: bubblewrap
(namespaces, no network namespace, seccomp). Each needs its own acceptance (network capture) on native hardware.
Parsers of untrusted files stay refused on a platform until its sandbox exists (already the behaviour).

## Consequences
Platforms become "supported" only through the matrix in `docs/platform/PLATFORM-VERIFICATION-MATRIX.md` (native installed acceptance).

## Integration note (2026-12-18): two credential mechanisms, one rule

The macOS shell (ADR 0011) keeps the launch bearer inside native Python and adds it in a `WKURLSchemeHandler`; the page never holds a
credential, so no cookie is needed there. The bootstrap cookie (D1) stays server side for platforms whose web view cannot intercept
sub-resource requests (a Linux shell). The server accepts either; neither replaces the other and neither may put a credential in
JavaScript, a URL or a log. Windows keeps its WebView2 header hook. Choosing one mechanism per platform is recorded in
`core/platform_support.py` (`credential_delivery`).
