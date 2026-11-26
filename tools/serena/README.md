# Serena (development only; must not ship) — NOT ENABLED
- `requirements.lock`: `serena-agent==2.1.0` (PyPI, GPL-3.0-or-later; PyPI homepage github.com/oraios/serena), Windows/Python 3.11, 77 pins with SHA-256 hashes. Resolved only; never installed or run.
- Resolution used declared metadata for `proxy-tools==0.1.0` (source-only, so installing it runs its build code).
- OSV check 2026-11-26 (`reports/serena-osv-20261126.log`): advisories for filelock 3.25.2, werkzeug 3.1.7 (both pinned exactly by serena-agent) and soupsieve 2.10; includes HIGH.
- Not reviewed: Serena source, network behaviour, publisher provenance.
- The installed `serena` plugin runs unpinned GitHub code through `uvx`. **Keep that plugin disabled**; the lock does not change its manifest. Any future use needs approval, a separate hash-verified environment and an MCP entry pointing to it.
