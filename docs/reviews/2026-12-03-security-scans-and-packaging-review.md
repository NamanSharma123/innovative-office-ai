# Security scans and packaging review, 2026-12-03
Internal developer review. It is not VAPT, an independent audit or any certification.

## Tools
Installed with owner approval from `requirements/security.lock` with `--require-hashes` from pypi.org into an isolated environment outside the repository: bandit 1.9.4, pip-audit 2.10.1, cyclonedx-bom 9.0.0. Licenses are permissive or MPL-2.0 (certifi, fqdn); none ships.

## Results
Raw output: `reports/security-20261203/` (not in Git).

| Scan | Result |
|---|---|
| pip-audit: runtime, dev, test, build, packaging, security locks | PASS, no known vulnerabilities |
| npm audit, production dependencies | PASS, 0 |
| npm audit, all dependencies | **FAIL**, 1 critical: `cross-spawn` 7.0.6, GHSA-ghv9-86vm-4v8m |
| Bandit, `apps/backend` and `apps/desktop` (5668 lines) | 0 High, 2 Medium, 13 Low |
| Bandit, `scripts/packaging` and `scripts/dev` (345 lines) | 0 High, 0 Medium, 5 Low |
| CycloneDX, runtime lock | `security/sbom/python-runtime.cdx.json` |
| ZAP, Gitleaks | NOT RUN (not pinned or approved) |

## Triage
- **cross-spawn (open):** a development-only transitive dependency of ESLint; not in the product. It is reached only when linting. Fixing it changes the lock file, so it needs approval of the new pinned version.
- **Bandit B314, `validator.py`:** parses untrusted XML. Every part passes `_xml_guard` first, which refuses DOCTYPE, ENTITY, UTF-16 and non-UTF-8 declarations, so entity expansion is not reachable. Accepted; `defusedxml` is not added.
- **Bandit B314, `profile.py`:** parses the settings file inside the application's private, per-job LibreOffice profile. Accepted.
- **Low findings:** subprocess use with argument lists and no shell, two `assert` statements used for type narrowing, XML module imports. Accepted.

## Packaging review
| ID | Severity | Finding | State |
|---|---|---|---|
| PK1 | Medium | `Install.ps1` copied files that `SHA256SUMS.txt` did not list, such as a planted library | Fixed; checked by `verify_alpha.py` |
| PK2 | Medium | The package is unsigned: whoever can change the package can change the list and the scripts too | Open; needs a code-signing certificate |
| PK3 | Low | `-Target` may be a folder other accounts can write; the installer does not set access rights | Open; the default is under the user's own profile |
| PK4 | Low | `--data-dir` skipped the configured-folder checks (previous L3) | Fixed |
| PK5 | Low | `--ui-dir` is accepted by the packaged program; a same-user process can already do more | Open |
| PK6 | Low | `Uninstall.ps1` removes `app` recursively; Windows PowerShell may follow a junction someone with the same account placed there | Open |

## Storage finding M2 (parent of a configured data folder)
Fixed. `verify_ancestors` requires every folder above a configured data folder to have a trusted owner and to give no other account delete, delete-child, change-permissions or take-ownership rights (the drive root's own delete right is ignored). Unreadable or unknown entries are refused. TEST-STO-10 and TEST-STO-11. The default location is not checked. Limit: it is a check at startup, not a lock against later changes by an account that can already change permissions.
