# Internal security review — P1-05 and P1-06 (commits 422a08c, d8dbf0d)
Date 2026-11-27. Reviewer: the project's read-only `security-reviewer` AI agent (user-requested). **Static reading only; the reviewer executed nothing. Not independent VAPT, source-code audit or certification.**

No Critical, High or Medium findings. Reviewer's view: authentication, exact Host/Origin, separation of the scrape credential, route-template labels, redacted logging, exclusive port ownership (Windows), job-object settings and shutdown order held up as written.

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| G1 | Low | A local client that trickles header bytes can hold all 64 connections and stall the UI; `channel_timeout` is idle time only. No token needed | OPEN, residual risk proposed for acceptance (T-20). No complete fix in Waitress. Not runtime-tested. P1-07 UI reports a timed-out service |
| G2 | Low | Records emitted with no handler configured reach stderr unredacted through `logging.lastResort` | FIXED, regression test (TEST-OBS-02) |
| G3 | Low | Refused requests (400/401/403) left no security event | FIXED: value-free `request_rejected`, at most one per status per 60 s with a count. RESIDUAL: a burst's tail is counted only in the next event |
| G4 | Low | Responses over 1 MiB would be spooled to the system temp folder | FIXED for bounded in-memory responses (`outbuf_overflow` 17 MiB). Larger outputs: T-21, P1-09 |
| G5 | Low/Info | Resource snapshot reported 0 for unreadable child memory and for the first CPU sample | FIXED: both report null; OpenAPI updated |
| G6 | Info | Lifecycle edges: job assignment window; `spawn` cleanup can mask the first error; `close` timeout; unrestricted Popen options; class lock released after an unclean stop | OPEN: P1-09 (first item already a documented residual) |
| G7 | Info | Threat-model wording: no 429 exists; T-14 incomplete; no runtime code issues a scrape credential, so a working lab scrape does not exist | FIXED in threat model v0.2 |

## Static-serving requirements given for P1-07
Serve inside the guard; exact GET/HEAD allow-list that skips only the bearer check and never marks the request authenticated; no request-derived filesystem paths; no SPA fallback over `/api/` or `/metrics`; fixed MIME table; CSP unchanged; no token in the shell; bounded route labels; negative tests.

## Not reviewed
`core/errors.py` and `core/api_exceptions.py` (use only), several test files, packaging, diagnostic scripts, traceability, library internals, Linux/macOS, and all code written after d8dbf0d (including the fixes above and P1-07).
