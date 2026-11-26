# ADR 0001 — Desktop architecture
Status: **Accepted for Phase 1 design** (2026-11-26, P1-01), subject to runtime verification and dependency approval. Nothing below has been run in the product yet.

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

## Other decisions
- Django **5.2.19 LTS** (extended support to April 2028). Plan migration to the next LTS before then; 6.1 is not LTS.
- Package management: uv with hash-pinned universal locks in `requirements/`; npm with `package-lock.json`. See `docs/dependencies/dependency-plan.md`.
- TypeScript 6.0.3: typescript-eslint 8.74.0 supports <6.1.0, so not 7.0.2.
- `drf-spectacular` is development-only: generate the OpenAPI schema at build time.

## Platform constraints and open risks
| Item | Risk / required evidence |
|---|---|
| UNO bridge | LibreOffice not installed: NOT RUN. Verify bundled interpreter, IPC, shutdown (P1-10) |
| pywebview Windows | Needs WebView2 runtime and .NET Framework (this machine: 158.0.4370.33, release 534296). Offline installer must supply or check both |
| pywebview wheel | Bundles WebView2 DLLs, WebBrowserInterop DLLs and an Android jar; only its own license file seen. Confirm redistribution notices; exclude unused files |
| pywebview Linux | Its metadata declares no GUI binding. GTK/WebKitGTK bindings must be supplied; compatibility of distro bindings with a bundled 3.14 is unverified and may require building them. Do not use a Qt backend that bundles a browser |
| macOS | pyobjc resolves; native test and per-architecture signing NOT RUN |
| `proxy-tools` | Source-only; `setup.py` reviewed (plain setuptools call, no custom commands); module source not reviewed; MIT declared, no license file in sdist. Build with pinned `build.lock`; ship the built wheel |
| PyInstaller | 6.22.3 resolves; packaging and clean-machine run NOT RUN |
| Process restriction | OS-specific sandbox design pending (P1-02) with residual risks |
| Native libraries | CPython, SQLite, lxml's libxml2/libxslt and .dll files are not covered by the OSV package check (V2-AUDIT native CVE review pending) |

## Consequences
A launcher is not an embedded editor. Native builds and signing need each target OS.
