# Innovative Office AI — development instructions
Owner: Innovative AI Solutions. Product is planned, not implemented.

## Authority
The complete, unchanged product specification is `docs/specs/PRODUCT-CONTRACT.md`. Before the first implementation session, read it completely, including v2 and v3. At each later task read the relevant sections and applicable acceptance gates (line map: `docs/specs/INDEX.md`); reread the complete contract at phase boundaries or after changes. v2 offline/security requirements control all phases. Owner-authorised addendum `docs/specs/ADDENDUM-001-MACROS.md` (macro support) adds requirements without changing the contract; its execution gate keeps macros disabled until the isolation boundary is verified. Owner-authorised addendum `docs/specs/ADDENDUM-002-INTEGRATED-SUITE.md` (every supported document opens inside the application) adds acceptance requirements; it does not enable opening, which stays behind ADR 0003. If uncertain, read the contract. Never weaken it to save tokens. This file is a summary; omission here does not waive a requirement.

## Non-negotiables
- Python, Django/DRF, Waitress, React/TypeScript/Vite/Tailwind, pywebview, SQLite, LibreOffice/UNO. No Rust/Tauri/Electron; no editor from scratch. A launcher is not an embedded editor.
- Strictly offline shipped product and children, authenticated loopback only; no telemetry, cloud fallback, external assets or mandatory online activation. Signed local updates and optional model packs. Development tools must not ship. No mandatory Redis, Docker, Grafana or Prometheus server in the client (lab-only).
- Security from P1: threat model, hostile document handling (macros off), restricted native processes, safe paths, no unsanitized shell input, local authentication, redacted logs, DEBUG=False in product, least privilege. Preserve v2 gates.
- P1 includes genuine office launch/create, DOCX generation, latency instrumentation, test harness, offline clean-VM evidence and threat model.
- No fake successes or invented results. Performance figures are targets until measured. Never fabricate or claim VAPT, RITES, GeM approval or full Microsoft compatibility.
- Preserve existing work and users' original files. No destructive operations, push, publish, production deployment, purchases or signing-key access without authorization. No secrets, customer files or proprietary binaries in source. Respect licenses.
- No unapproved dependency, plugin or tool installs; verify license and compatibility first, pin versions.
- Run real milestone tests and record failures or NOT RUN. Skipped/unrun is not passed. Do not advance phases until mandatory gates pass.

## Reporting every task
`docs/FEATURE-VERIFICATION-MATRIX.md` holds three independent statuses per feature: Implemented (code exists), Working (executed in the actual running desktop application), Verified (tests and acceptance criteria passed). Never infer one from another; no PASS without evidence. Update it after every milestone; no phase is complete until its mandatory features are Verified.
Every task report, and its `docs/progress.md` entry, answers: What was implemented? What actually works? What was verified? Which tests were executed? What failed or remains blocked?

## Efficient execution
1. Check git status (if a repo), `docs/progress.md` and `docs/tasks.md`. State lives in these files, not in chat history.
2. Choose one bounded task. Read relevant contract sections and relevant symbols only. Use local search or LSP; Serena only if installed with approval. Don't re-read unchanged large files. Never omit relevant security context.
3. Implement the smallest coherent change; run targeted tests and required milestone gates. Save full output under `reports/` and show only failure excerpts and summaries. Never truncate evidence files or hide errors.
4. At most three targeted attempts for a recurring failure; then record the blocker. Update progress (commands, outcomes, files, remaining tasks, phase, next step) and tasks.
5. Stop at task boundary or budget/permission blocker. Do not loop. Use sequential tasks; no subagents unless needed. Reserve stronger models for complex architecture/security/UNO issues.

## Exclusions for routine search only
Skip dependency trees, virtualenvs, build artifacts, binaries, model weights, generated reports and large fixtures unless required. Skip `Innovative_Office_AI_Claude_Kit/` and `docs/backup/`. Never upload credentials, signing keys, customer documents or sensitive logs. Do not use remote MCP for confidential code/data.
