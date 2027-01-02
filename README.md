# Innovative Office AI

An office suite for Mac, Windows and Ubuntu that works without internet, by [Innovative AI Solutions](https://innovativeais.com/). Proprietary software: see [LICENSE](LICENSE).

> **Status: unsigned internal alpha. Not for release or distribution.** Use synthetic documents only. No independent security assessment, certification or compatibility claim exists.

**New here? Read [AI.md](AI.md) first.** It explains the state of the project, its rules, the setup and what to do next.

## What it does

| Part | State |
|---|---|
| Writer, Sheets, Slides | New documents can be made, edited, saved and printed |
| PDF Studio, document OCR (English, Hindi), Hindi–English translator | Work offline. Have a person check every translation |
| Secure Locker, formula builder, templates, recovery, recent files | Work |
| Opening Office files made elsewhere | **Off** until an independent security review |
| Macros | **Off** until an independent security review |
| AI Assistant | **On hold**, waits for the owner's decision |

"Work" means shown by a named test on a development or hosted machine. The evidence for each item and system is in the [acceptance ledger](docs/PHASE-ACCEPTANCE-CHECKLIST.md).

## What is where

| Folder | What it is for |
|---|---|
| [`apps/`](apps/README.md) | The product: the local service, the window and the page |
| [`tests/`](tests/README.md) | All automatic tests, sorted by kind |
| [`scripts/`](scripts/README.md) | Developer tools: setup, packaging, checks in the real window. Never shipped |
| [`docs/`](docs/README.md) | Specification, decisions, progress, guides for people |
| `security/` | Threat model, internal reviews, list of components |
| `requirements/` | Python packages, pinned with hashes |
| `third_party_licenses/` | License texts of everything that is shipped |
| `benchmarks/` | Speed measurements run by hand on a Windows development computer |
| `observability/` | Dashboards for the test lab. Never part of the product |
| `.github/workflows/` | Automatic tests on Windows, Ubuntu and Mac |
| `.claude/`, `CLAUDE.md` | Rules for AI coding assistants |

`build/` and `reports/` appear on a developer's computer only. They hold built applications and test evidence, and are not in Git.

## Get started

Setup, tests and builds: [AI.md, section 4](AI.md#4-set-up-run-test), with the details in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

Changes follow [CONTRIBUTING.md](CONTRIBUTING.md) and the [product specification](docs/specs/PRODUCT-CONTRACT.md). Report security problems as described in [SECURITY.md](SECURITY.md).
