# Performance baseline
Measured values only. Machine: Windows 11 (10.0.26300), i5-1235U, 7.7 GB RAM; developer machine with uncontrolled load, **not** the controlled reference run. No release budget is claimed as met.

## Instrumentation overhead (2026-11-26, P1-05)
`.venv\Scripts\python.exe benchmarks\instrumentation_overhead.py 5000`: in-process WSGI call (no socket), one thread, authenticated `GET /api/v1/health/`, 200 warm-up and 5000 measured requests per variant, batches of 100 with alternating order. Single run; Python 3.14.10.

| Variant | p50 ms | p95 ms | p99 ms |
|---|---|---|---|
| Security guard only | 0.2442 | 0.5965 | 0.9397 |
| With PerformanceMiddleware (metrics, query tracking, Server-Timing) | 0.2966 | 0.6652 | 0.9613 |
| Added at p50 | 0.0524 | | |

Excludes logging output (only slow or failed requests are written), sockets, Waitress and the UI. These figures are **not** health endpoint latency over HTTP.
Raw output (local): `reports/instrumentation-overhead-20261126.log`. `tests/performance` has only a loose regression bound (<2 ms added p50).

## Backend startup (2026-11-26, P1-06)
`.venv\Scripts\python.exe benchmarks\startup\backend_startup.py 20`: 20 consecutive new processes after 1 discarded run, warm file cache, temporary data folder. Nearest-rank percentiles.

| Measure | min | p50 | p95 | max |
|---|---|---|---|---|
| Server start to first authenticated health (ms) | 198 | 283 | 387 | 436 |
| Whole `--check` process, including interpreter, imports and shutdown (ms) | 1008 | 1376 | 1728 | 1949 |

**Not** the product startup budget: no window, WebView2, dashboard or cold start. Raw output: `reports/backend-startup-20261126.log`.

## Dashboard in headless Edge (2026-11-27, P1-07)
`tests/e2e` (run by `scripts/check.ps1`): real Waitress server in the test process, built UI, Edg/158.0.4370.33 headless, stand-in token bridge, one browser process, 1 first load then 20 reloads (`Cache-Control: no-store`, so assets are fetched again). Times are from navigation start, nearest-rank. Values are from one run; two earlier runs gave warm ready p95 of 150 and 179 ms.

| Measure | samples | p50 ms | p95 ms |
|---|---|---|---|
| Dashboard showing "Local service ready" | 20 | 101 | 128 |
| First contentful paint (entry missing on some reloads) | 9 | 108 | 144 |
| First load in a new browser profile, ready | 1 | 134 | |

Bundle (Vite 8.3.8): main JS 235.12 kB (74.51 kB gzip), CSS 12.40 kB (3.76 kB gzip), lazy Settings chunk 4.76 kB; the other lazy chunks are under 0.6 kB each. The server does not compress.

**Not** the product dashboard budget: no desktop window, no WebView2 host, no process or backend start, no cold start.

## NOT RUN
Health p95 over HTTP, cold startup, warm and cold dashboard startup, process-tree RSS, Locust load and soak, OCR and document timings (P1-12 and later). Packaging probe timings are in `packaging-probe.md` and are not product startup.
