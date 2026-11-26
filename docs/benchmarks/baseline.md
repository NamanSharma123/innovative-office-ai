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

## NOT RUN
Health p95 over HTTP, startup (20 cold/warm repetitions), process-tree RSS, Locust load and soak, OCR and document timings (P1-12 and later). Packaging probe timings are in `packaging-probe.md` and are not product startup.
