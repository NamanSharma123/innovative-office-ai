# ADR 0001 — Desktop architecture
Status: **Proposed** (2026-11-26). Stack is fixed by the contract; version and runtime choices are unverified.

## Decision (from C-ARCH, V2, V3)
React static build served same-origin by Django/Waitress on 127.0.0.1 with an ephemeral port; pywebview opens it after health readiness. Per-launch token, Host/Origin and CSRF checks, restrictive CSP, minimal bridge, no remote navigation, no LAN listener. SQLite WAL. Native and CPU-heavy work in supervised separate processes; job state in SQLite. LibreOffice runs as real separate windows behind an adapter. Conversion workers use dedicated profiles, serialized per profile, macros off, apart from GUI sessions.

## Open decisions
| Item | Current finding | Needed |
|---|---|---|
| Python version | 3.14.0 default; 3.11.15 via uv | Check support of pywebview and its Windows backend, PyInstaller, Django/DRF and the LibreOffice UNO runtime before pinning |
| UNO bridge | LibreOffice not found | Install, then test its bundled Python/UNO. Proposed: separate bridge process under that interpreter; never pip-install an arbitrary `uno` |
| Package managers | uv 0.12.3, npm 11.17.0; no lockfiles | Confirm, then pin and lock |
| Native process restriction | Not designed | OS-specific sandbox design with residual risks (V2-SEC) |
| WebView2 | 158.0.4370.33 on this machine | Offline runtime packaging for clean machines |

## Compatibility evidence (2026-11-26, PyPI metadata only; no install or runtime test)
Log: `reports/pypi-compat-20261126.log`.
- Django 6.1.3 requires Python >=3.12. With 3.11 use Django 5.2 LTS (5.2.19 listed 3.11–3.14).
- Checked P1 packages offer Windows wheels for 3.11 and 3.14, except `proxy-tools` 0.1.0 (pywebview dependency, source-only): review it and build it in the controlled pipeline for offline packaging.
- pythonnet 3.2.1 requires >=3.11,<3.16. Several packages do not list 3.14 classifiers.
- Provisional: 3.11 + Django 5.2 LTS is feasible. Before pinning, weigh 3.11's shorter remaining security support against 3.12/3.13 (verify dates). Linux and macOS unchecked.

## Consequences
A launcher is not an embedded editor. Native builds and signing need each target OS.
