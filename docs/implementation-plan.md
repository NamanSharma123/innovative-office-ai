# Implementation plan
Status: setup only; no application code. Updated 2026-11-26.

## Findings
- Workspace had only `CLAUDE.md` and the starter kit. No README, lockfiles, code or git repository.
- Environment and missing tools: see `docs/progress.md`.

## Constraints
- This is one Windows 11 machine (i5-1235U, 7.7 GB RAM). It is not by itself the reference benchmark proof, nor a clean VM.
- Ubuntu/Debian and both macOS architectures need native systems: NOT RUN.
- Path contains repeated spaces; quote all paths and test tooling against it.

## Layout (C-LAYOUT merged with V3-LAYOUT; create only when a task needs a path)
- `apps/`, `engines/`, `model_packs/`, `resources/`, `infrastructure/`, `third_party_licenses/`: as C-LAYOUT.
- `apps/backend/core`, `apps/backend/workers`, `apps/frontend/src/services`: add the V3 files to these same directories.
- `apps/backend/modules/security`: application code. Top-level `security/{threat-model,policies,sbom}` (V2): artifacts.
- `packaging/{windows,linux,macos,offline_bundle,oem}`: one `offline_bundle`.
- `tests/{unit,integration,contract,e2e,native,compatibility,performance,security,offline,oem,installers,regression}`: union.
- `docs/{adr,benchmarks,debugging,testing,inspection,audit,deployment}`.
- Root `benchmarks/`: harness, fixtures, raw results. `docs/benchmarks/`: summaries.
- `observability/` (lab only, excluded from installer), `scripts/{benchmark,diagnostics,offline_validation}`, `.github/workflows/`.
- `reports/`: ignored local raw logs.

## Phase scope
P1 is broken into tasks in `docs/tasks.md`. P2–P6 follow C-PHASES and are broken down after the prior gate passes.

## P1 acceptance gate
C-START, C-PHASES P1, C-DOD (as applicable), V2-OFFLINE/V2-SEC/V2-AUDIT P1 evidence and V3-LAYOUT P1 list: real create/open/save for DOCX/XLSX/PPTX, DOCX generation, missing-engine state, no orphan processes, threat model, offline clean-VM proof, latency instrumentation, test harness, measured baseline or NOT RUN with blocker. NOT RUN mandatory items keep the gate open.
