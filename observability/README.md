# Lab observability (never part of the customer installer)

Files: `grafana/dashboards/ioai-lab.json`, `alerts/ioai-lab.rules.yml`.

**Status: NOT RUN.** Neither file has been loaded into Prometheus or Grafana (neither is installed or approved).
`tests/unit/test_observability_assets.py` only checks that every queried metric exists in the application.

Still missing before live scraping is possible:
- A lab runner that starts the engineering profile and hands a short-lived scrape credential to Prometheus. The
  product entry point forces the desktop profile, so no real process exposes `/metrics` today. The runner creates a
  credential file, so it needs a security review first.
- Prometheus scrape configuration and Grafana provisioning, written with that runner. Both must bind to loopback,
  require authentication, disable telemetry and update checks, and use no remote write or cloud plugins.
