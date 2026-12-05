# Dependency plan (P1-01, 2026-11-26)
A–D approved and installed 2026-11-26 (see ADR 0001 for evidence). Security, benchmark and packaging groups are NOT installed. Exact transitive pins and hashes are in the lock files. Per-package licenses and advisories: `python-inventory.md`.

## Python groups (target 3.14.10)
| Group | Lock (pins) | Direct pins | Ships | Install at |
|---|---|---|---|---|
| Runtime | `runtime.lock` (26, incl. platform-specific) | django 5.2.19, djangorestframework 3.18.3, waitress 3.0.2, pywebview 6.2.1, psutil 7.2.2, prometheus-client 0.26.0, python-docx 1.2.0 | yes | P1-03 |
| Development | `dev.lock` (25) | ruff 0.17.6, mypy 2.4.1, django-stubs 6.1.2, djangorestframework-stubs 3.18.2, drf-spectacular 0.30.0 | no | P1-03 |
| Testing | `test.lock` (16) | pytest 9.2.0, pytest-django 4.14.0, pytest-cov 7.1.0, openpyxl 3.1.5, python-pptx 1.0.2 | no | P1-03 |
| Build backend | `build.lock` (1) | setuptools 84.2.1 | no | P1-03 |
| Security (separate env) | `security.lock` (53) | bandit 1.9.4, pip-audit 2.10.1, cyclonedx-bom 9.0.0 (pins in lock) | no | P1-13 |
| Packaging | `packaging.lock` (8) | pyinstaller 6.22.3 | bootloader only | P1-14 |
| Benchmark (separate env) | `benchmark.lock` (41) | locust 2.47.0 | no | P1-12 |

The `django-stubs` 6.1.x line against Django 5.2 must be confirmed when mypy first runs.

## Frontend (`apps/frontend/`)
- Ships: react 19.3.1, react-dom 19.3.1 (plus scheduler 0.28.0).
- Dev/test: TypeScript 6.0.3, Vite 8.3.8, Tailwind 4.3.5, ESLint 10.15.0, typescript-eslint 8.74.0, Vitest 5.1.2, Testing Library, jsdom 31.0.1; full list in `package.json`.
- 280 lock entries. Entries without own integrity hash: 6, all bundled inside a parent package. All resolved from registry.npmjs.org.
- Only install script: optional macOS `fsevents`. Local Node 24.19.0 satisfies the checked `engines` of Vite, Vitest, jsdom and ESLint.

## Verification results
| Check | Result |
|---|---|
| OSV, 133 unique Python pins | no advisories listed |
| `npm audit` on the lock | 0 vulnerabilities |
| npm signature/attestation check after `npm ci --ignore-scripts` | PASS: 238 signatures, 112 attestations |
| `proxy-tools` module source review | PASS: single proxy class, imports only `sys`, no I/O, network or dynamic code |
| Wheel hash match, clr-loader, proxy-tools, pywebview | PASS |
| Windows runtime probes | PASS (ADR 0001) |
| Other source review, native CVE review, PyInstaller, Linux/macOS native | NOT RUN |

## Licenses (declared metadata; not legal advice)
- Python runtime: BSD, MIT, Apache-2.0, PSF-2.0, ZPL 2.1 (waitress). `clr-loader` declares none in metadata; its wheel LICENSE is MIT.
- GPL: `pyinstaller` and hooks (build tool; PyInstaller documents a bootloader exception: confirm its text before release). Serena (GPL) is not part of any group.
- MPL-2.0: `pathspec` (dev), `certifi`, `fqdn` (security env), npm `lightningcss*` (build). CC-BY-4.0: `caniuse-lite` (build). BlueOak-1.0.0: 4 npm packages.
- Python and npm packages need notices in `third_party_licenses/` and an SBOM before release. LibreOffice license and redistribution terms: review before bundling.

## Not yet pinned
- Gitleaks, Semgrep (1.187.0 resolves on Windows/3.14 metadata; not locked), Trivy, OWASP ZAP, Playwright: pin and verify at P1-07/P1-13.
- Optional features (P2–P5), pin and review at their phase, never in the P1 install: pypdf, pypdfium2, Pillow; Tesseract + English/Hindi data, OpenCV; native TTS, whisper runtime, IndicTrans2, Argos; llama.cpp bindings, FAISS, models; vetted encryption library; signing tools. openpyxl and python-pptx become runtime in P2.

## Approvals
A–D: approved and completed (A used the official python.org zip, side by side). E approved and completed: `packaging.lock` in `.venv-packaging`; see `../benchmarks/packaging-probe.md`.

### Original requests
| ID | Item | Needed by | Source |
|---|---|---|---|
| A | Python 3.14.10 x64, per-user, signature verified; keeps 3.14.0 | P1-03 | python.org installer |
| B | Project `.venv`: `runtime` + `dev` + `test` locks with `--require-hashes`, `build.lock` as build constraint | P1-03 | PyPI |
| C | `npm ci --ignore-scripts` from the frontend lock, then `npm audit signatures` | P1-03 | registry.npmjs.org |
| D | LibreOffice 26.8.3 x64, signature/checksum verified | P1-10 | download.documentfoundation.org |

Security, benchmark and packaging environments will be requested at their tasks. The support lifetime of the LibreOffice 26.8 line is unverified.

## Regenerate (from `requirements/`)
`uv pip compile <group>.in --config-file uv.toml --universal --python-version 3.14 --generate-hashes --only-binary :all: --no-binary proxy-tools --no-header -o <group>.lock` (omit `--no-binary` for build and benchmark). Compile `runtime` first.

## Added 2026-12-05 (owner approval 2026-12-04), runtime
| Package | Version | Declared licence | Use |
|---|---|---|---|
| pypdf | 7.2.0 | BSD-3-Clause | PDF structure |
| pypdfium2 | 5.15.2 | BSD-3-Clause, Apache-2.0 and the licences of the bundled PDFium libraries (`*.dist-info/licenses/BUILD_LICENSES`, must ship as notices) | Page pictures and text |
| pillow | 13.0.0 | MIT-CMU | Pictures |

Hashes in `requirements/runtime.lock`. pip-audit on that lock: no known vulnerabilities (Python advisories only; the native PDFium and image libraries are not covered). `cryptography` is approved and not yet installed.
