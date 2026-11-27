# ADR 0001 — Desktop architecture
Status: **Accepted for Phase 1 design** (2026-11-26, P1-01), with Windows dev-machine runtime probes (below). No product code had run when accepted.

## Architecture (C-ARCH, V2, V3)
- React static build served same-origin by Django/Waitress on 127.0.0.1, ephemeral port; pywebview opens that URL after health readiness. Use an external URL only: do not enable pywebview's own HTTP server.
- Per-launch high-entropy token, Host/Origin and CSRF checks, restrictive CSP, minimal bridge, no remote navigation, no LAN listener, DEBUG off.
- SQLite WAL; native and CPU-heavy work in supervised separate processes; job state in SQLite.
- LibreOffice runs as real separate windows behind an adapter. UNO code runs in a **separate bridge process under LibreOffice's bundled Python**, with a narrow validated local IPC; the app interpreter never imports `uno`, and no PyPI `uno` is installed. Conversion workers use dedicated profiles, serialized per profile, macros off, apart from GUI sessions.

## Python version: 3.14 (pin 3.14.10)
Sources fetched 2026-11-26: `reports/python-support-20261126.log` (peps.python.org release cycle, PEP 719, python.org files, djangoproject.com, LibreOffice `download.lst`).

| | 3.11 | 3.12 | 3.13 | 3.14 |
|---|---|---|---|---|
| Phase / end of life | security, 2027-10 | security, 2028-10 | security, 2029-10 | bugfix, 2030-10 |
| Latest release | 3.11.18 | 3.12.16 | 3.13.18 | 3.14.10 |
| Latest official Windows installer | 3.11.9 (2024-04) | 3.12.10 (2025-04) | 3.13.17 (3.13.18 has none) | 3.14.10 |
| Django 5.2 LTS | yes | yes | yes | yes (5.2.8+) |
| Runtime+test+packaging resolution, 4 targets | OK | OK | OK | OK |

- Resolution targets: Windows x64, manylinux_2_35 x64, macOS arm64 and x64; wheels only except `proxy-tools` (`reports/resolve-matrix-20261126.log`). Resolution is not a runtime test.
- LibreOffice bundled Python: 25.8 → 3.11.15; 26.2 → 3.12.16; 26.8 → 3.13.18. No checked branch matches every app choice; the bridge process makes this independent.
- Why 3.14: only compared version still receiving bugfixes and current official Windows/macOS installers; longest support.
- Fallback: 3.13.17, if a runtime test shows a 3.14 incompatibility (pywebview 6.2.1 does not declare a 3.14 classifier). It is not the latest security release in binary form.
- Obligation: 3.14 official binaries will also end when it enters its security phase (date to be verified against PEP 745). The release pipeline must then build CPython from verified source or upgrade. The installed 3.14.0 is outdated; do not build with it.

## Windows runtime evidence (2026-11-26, this development machine only)
| Check | Result | Evidence (`reports/`) |
|---|---|---|
| CPython 3.14.10 official python.org zip: SHA-256 and PSF signatures on core binaries | PASS (6 unsigned files: pip's vendored distlib launcher stubs) | session record |
| Hash-enforced install of runtime, dev, test (51 packages), `uv pip check` | PASS | `install-python-20261126.log` |
| Django 5.2.19 + DRF 3.18.3 served by Waitress 3.0.2 on 127.0.0.1 | PASS | `runtime-check-20261126.log` |
| pythonnet 3.2.1; pywebview 6.2.1 WebView2 window loads loopback page and evaluates JS | PASS | same |
| LibreOffice 26.8.3 (bundled Python 3.13.18): headless, named pipe, write DOCX/XLSX/PPTX, reopen DOCX, clean exit | PASS | `uno-probe-20261126.log` |
| Those files parsed by python-docx/openpyxl/python-pptx on 3.14.10 | PASS | `uno-parse-20261126.log` |
| App-to-bridge IPC, visible editor windows | NOT RUN (P1-10) |  |
| PyInstaller 6.22.3 one-folder probe (approval E) | PASS on attempt 2; see `docs/benchmarks/packaging-probe.md` | `pyinstaller-*-20261126.log` |
| Linux, macOS, clean machine, offline | NOT RUN |  |

Bridge launch rule found by the probe: LibreOffice's `python.exe` needs its own `PYTHON*` variables, so `-I` fails. Remove inherited `PYTHON*` variables and use `-s -P -B`.

LibreOffice 26.8.3: installer SHA-256 matched and The Document Foundation signature valid. Advisories page lists the latest fixes in 26.2.7/26.8.2. Support end about 2027-06-13 comes from secondary sources (the official wiki blocked automated access): verify, and plan the upgrade.
The Python zip replaces the proposed installer, which would have upgraded 3.14.0 in place. Location: `%LOCALAPPDATA%\Programs\IOAI-dev\cpython-3.14.10`.

## Other decisions
- Django **5.2.19 LTS** (extended support to April 2028). Plan migration to the next LTS before then; 6.1 is not LTS.
- Package management: uv with hash-pinned universal locks in `requirements/`; npm with `package-lock.json`. See `docs/dependencies/dependency-plan.md`.
- TypeScript 6.0.3: typescript-eslint 8.74.0 supports <6.1.0, so not 7.0.2.
- `drf-spectacular` is development-only: generate the OpenAPI schema at build time.

## Platform constraints and open risks
| Item | Risk / required evidence |
|---|---|
| UNO bridge | Bundled interpreter and shutdown probed; app-to-bridge IPC and editor sessions pending (P1-10) |
| pywebview Windows | Needs WebView2 runtime and .NET Framework (this machine: 158.0.4370.33, release 534296). Offline installer must supply or check both |
| pywebview wheel | Bundles WebView2 DLLs, WebBrowserInterop DLLs and an Android jar; only its own license file seen. Confirm redistribution notices; exclude unused files |
| pywebview Linux | Its metadata declares no GUI binding. GTK/WebKitGTK bindings must be supplied; compatibility of distro bindings with a bundled 3.14 is unverified and may require building them. Do not use a Qt backend that bundles a browser |
| macOS | pyobjc resolves; native test and per-architecture signing NOT RUN |
| `proxy-tools` | Source-only; `setup.py` reviewed (plain setuptools call, no custom commands); module source not reviewed; MIT declared, no license file in sdist. Build with pinned `build.lock`; ship the built wheel |
| PyInstaller | Probe passes on the build machine; installer and clean-machine run NOT RUN |
| Process restriction | OS-specific sandbox design pending (P1-02) with residual risks |
| Native libraries | CPython, SQLite, lxml's libxml2/libxslt and .dll files are not covered by the OSV package check (V2-AUDIT native CVE review pending) |

## Consequences
A launcher is not an embedded editor. Native builds and signing need each target OS.

## Amendment 2026-11-27 (P1-08): native credential injection, no JavaScript bridge
**Proposed with threat model v0.3; awaiting owner approval.**
- pywebview's `js_api`/`expose` are not used. In 6.2.1 `js_bridge_call` resolves arbitrary dotted names (including `__` names), returns tracebacks to JavaScript, and its stubs need `new Function`, which the CSP forbids.
- The launch token is added by a WebView2 `WebResourceRequested` handler; web messages and host objects are off; native features are authenticated API calls.
- Cost: three `EdgeChrome` methods are replaced, so pywebview is pinned at 6.2.1, the version is checked at launch, and any upgrade needs `tests/native` to pass.
- A new WebView2 profile per launch is stored under the application data folder and deleted on exit or at the next launch. Startup cost of this choice is not yet isolated (P1-12).

