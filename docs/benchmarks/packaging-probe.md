# PyInstaller compatibility probe (2026-11-26, approval E)
**Not an installer, not the product and not a benchmark.** One Windows 11 development machine (i5-1235U, 7.7 GB), uncontrolled load, no clean machine.

Setup: `.venv-packaging` (25 packages, hash-checked, `uv pip check` OK); PyInstaller 6.22.3 one-folder console build of `scripts/diagnostics/package_probe.py` with the real P1-04 backend. Pre-install: 5 packaging-only wheel hashes matched the lock; OSV: none listed for 8 pins; PyInstaller COPYING.txt contains the Bootloader Exception (not legal advice).

| Result | Value |
|---|---|
| Attempt 1 | FAIL: `No module named 'config.settings'` (relative `--paths` resolved against `--specpath`) |
| Attempt 2 (absolute paths, PYTHONPATH set at build) | PASS |
| Packaged checks (run from a temp folder with spaces and Hindi; PATH reduced to Windows folders) | PASS: Waitress health 200, no-token 401, spawn multiprocessing worker, lxml (libxml2 2.11.9) and DOCX in worker, pythonnet CLR, WebView2 window (one run); no leftover processes |
| Size | folder 61.9 MB (4369 files), zip 30.0 MB. Excludes LibreOffice, WebView2 runtime, .NET, models and the real frontend |
| Warm runs without window, n=10: process wall time | min 2981, median 3857, max 7569 ms (includes spawn worker and CLR; **not** product startup) |
| Same runs: script entry to first health response | min 197, max 613 ms (excludes bootloader and interpreter start) |
| First run with window, script entry to finish | 8409 ms (single run) |
| RSS of probe main process (window run, before window) | 93.7 MB; not a process-tree figure |
| Signature | NotSigned |

Excluded and absent from the module tables: development and schema settings, drf_spectacular, pytest, mypy, django-stubs.
To trim before release: django.contrib (admin and others), unused database backends, setuptools, unittest, Android jar, unused architecture loaders (django 21.9 MB). Build warnings: missing optional hidden imports (pycparser tables, Oracle backend). `multiprocessing.freeze_support()` is required.
Limits: the build host's runtime could mask missing prerequisites; clean-VM, installer, signing, antivirus and offline behaviour NOT RUN.
Evidence (local): `reports/pyinstaller-{license,build,run}-20261126.log`.
