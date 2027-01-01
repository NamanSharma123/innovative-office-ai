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

## Desktop startup in the real window (2026-11-27, P1-08)
`.venv\Scripts\python.exe benchmarks\startup\desktop_startup.py 20`: 20 launches after 1 discarded run, source build (not packaged), warm file cache, new WebView2 profile each launch (product behaviour), WebView2 158.0.4370.33, developer machine with uncontrolled load. Nearest-rank. Includes up to about 20 ms of harness polling. "Ready" is the dashboard showing "Local service ready".

| Measure (ms) | min | p50 | p95 | max |
|---|---|---|---|---|
| New process to ready | 2634 | 3496 | **6076** | 7959 |
| From `run_desktop` entry: server ready | 28 | 41 | 79 | 80 |
| window shown | 823 | 1053 | 2237 | 2781 |
| page loaded | 1574 | 1983 | 3355 | 4805 |
| dashboard ready | 1691 | 2159 | 3567 | 5120 |

| Memory at ready, 7 processes (MB) | min | p50 | p95 | max |
|---|---|---|---|---|
| Sum of resident sets (shared pages counted more than once) | 446 | 448 | 451 | 452 |
| Sum of private (USS) memory (lower bound) | 169 | 170 | 171 | 171 |

**Targets missed or unproven (C-PERF):** warm startup p95 <=3 s is **missed** (6.1 s; p50 also above 3 s). The 150-300 MB RSS target is **not met by the resident-set sum**; USS is below it but excludes shared memory. Unprofiled candidates: interpreter and import time before `run_desktop` (about 1.3 s at p50), WebView2 creation and the fresh profile. No optimisation or release claim yet (P1-12). Cold startup and 4 GB hardware NOT RUN. Raw output: `reports/desktop-startup-20261127.log`.

## Job API over loopback HTTP (2026-11-27, P1-09)
`.venv\Scripts\python.exe benchmarks\jobs_api.py 200`: one sequential client on one connection, real server and SQLite (WAL, synchronous=FULL), database-backup jobs, history up to the 200-job cap, developer machine. 200 samples each after 20 warm-up requests, one run, nearest-rank.

| Request (ms) | p50 | p95 | p99 | max | contract target (p95) |
|---|---|---|---|---|---|
| GET health | 6.0 | 20.2 | 27.5 | 31.2 | <=30 |
| POST backup (job submit, 202) | 41.1 | 71.6 | 87.8 | 132.9 | <=200 |
| GET jobs list | 19.2 | 38.9 | 54.0 | 94.1 | <=100 |

12 submissions met the 32-job queue limit (429) and were retried; refusals are not timed. Within targets for this workload only: **not** the controlled reference run or the Locust load test. Health was measured with job history present and background jobs possibly running. Raw output: `reports/jobs-api-20261127.log`.

Dashboard timings in headless Edge varied between runs on this machine: warm ready p95 128 ms to 304 ms (Edge also updated from 158.0.4370.33 to .45 during the session; cause not isolated).

## LibreOffice engine and editor (2026-11-27, P1-10)
`.venv\Scripts\python.exe benchmarks\engine_create.py 10`: LibreOffice 26.8.3.1, blank documents through the real job service, a new engine and new profile per operation, developer machine, warm file cache, one run of the script. Nearest-rank over 10 samples per type (a p95 of 10 samples is the maximum). Memory and CPU are sampled every 100 ms over the engine process tree and can miss short peaks.

| | Writer p50 / max | Sheets p50 / max | Slides p50 / max |
|---|---|---|---|
| Job total: engine, create, verify, publish (ms) | 3353 / 3873 | 2849 / 3113 | 3095 / 3298 |
| of which engine start (ms) | 2130 / 2341 | 2228 / 2436 | 2128 / 2336 |
| create and store (ms) | 342 / 422 | 158 / 340 | 362 / 505 |
| reload check (ms) | 404 / 518 | 50 / 99 | 112 / 143 |
| Queue wait (ms) | 3.8 / 7.5 | 3.9 / 4.2 | 3.8 / 10.0 |
| Engine tree peak RSS sum / USS (MB) | 248 / 119 | 182 / 68 | 202 / 85 |
| Engine processor time (s) | 1.7 / 2.0 | 1.3 / 1.6 | 1.7 / 1.7 |

Native editor, window showing the document: p50 1.82 s, p95 2.02 s (10 launches after 1 discarded profile-creating launch, one small synthetic DOCX). One real-dialog desktop run: 5.4 s from confirming the save to the success message, 7.8 s until the editor window was seen (first editor launch with a new profile).

Against C-PERF: normal document open <=4 s was met for this small warm-profile case only. Creating a blank document takes about 3 s, mostly engine start; if the 2 s template-generation target is applied to it, it is missed. A long-lived engine would be faster but shares state between documents; not changed.

## Desktop startup repeated after P1-10 (2026-11-27)
`desktop_startup.py 20`, same method as the P1-08 run: process to ready p50 2396 ms, p95 3204 ms, max 4314 ms (target p95 <=3 s: **still missed**). Memory at ready: RSS sum p50 453 MB, USS 175 MB (RSS target **not met**). The earlier run measured p95 6076 ms; the difference was not isolated and is attributed to no change in the product. Both runs are kept for P1-12.

## Engine and editor after the per-launch profile (2026-12-01)
`benchmarks\engine_create.py 10`, same machine and method as 2026-11-27, 10 samples per type (p95 = maximum).

| Job total, ms | p50 | p95 |
|---|---|---|
| Writer | 3362 | 5292 |
| Sheets | 2706 | 3109 |
| Slides | 3085 | 3402 |

Queue wait p50 4 ms. Engine peak RSS sum about 249 / 183 / 203 MB (USS 119 / 69 / 85). Native editor window visible: **p50 3.07 s, p95 3.92 s**, was 1.82 / 2.02 s with a shared profile: the cost of a new profile per launch (security fix J1/J2). Still within the 4 s open target for one small warm-cache document, with little margin; 4 GB hardware, large documents and cold cache NOT RUN. Raw output: `reports/engine-benchmark-20261201.log`. For P1-12: startup (3.2 s p95) and memory (about 453 MB RSS sum) from 2026-11-27 were not remeasured.

## NOT RUN
cold startup, cold dashboard startup, Locust load and soak, OCR and large-document timings (P1-12 and later). Packaging probe timings are in `packaging-probe.md` and are not product startup.

## Editor-open and engine-start breakdown (2026-12-02, input to P1-12)
Question: why did opening grow from about 2.0 s to 3.9 s (p95)? `benchmarks\editor_open_breakdown.py 15`, evidence `reports/editor-open-breakdown.json` and `.log`. Conditions interleaved in one session, 15 samples each (so **p95 is the maximum of 15**), one small synthetic DOCX, warm file cache, LibreOffice 26.8.3.1. Two conditions are **measurement only** and not in the product: a reused profile (rejected by review J1/J2) and a copy of an initialised profile.

| Editor window visible, ms | p50 | p95 (max) |
|---|---|---|
| New empty hardened profile per launch (the product) | 4542 | 6337 |
| Reused profile (measurement only) | 2625 | 3785 |
| New randomly named copy of an initialised profile (measurement only) | 3260 | 4503 |

Where the product's time goes (p50, ms): old-profile cleanup before launch 172 (a scan of all running processes costs about 97 plus deleting the previous profile); writing the hardened settings 3; creating the process 15; **first-run initialisation of an empty profile about 1,900** (new minus reused); everything else, LibreOffice's own start and window, about 2,600. The product's own work is therefore about 4% of the time and the new-profile cost about 42%.

Headless engine start (p50, ms): new profile 2441, reused 1033 (about 1,400 for first-run initialisation); whole job 4294 against 2626. The reused case had one 7 s outlier.

Reading:
- The increase is caused by the security fix that creates a new profile per launch, as already suspected; **profile creation is the largest contributor**, not engine start or the application's code. All protections were kept.
- Absolute numbers drift between sessions on this machine: the earlier 2.0 s and 3.9 s values come from different runs, and 3.07 s p50 on 2026-12-01 against 4.5 s today for the same code. Do not compare absolute values across sessions.
- Candidates for P1-12, **not implemented** (each needs security review): (1) run the old-profile cleanup after the window is up, not before, about 0.17 s; (2) start the launch from a copy of an application-created, initialised profile template, which here saved about 1.3 s while keeping a new, randomly named profile per launch; the template would need a private folder, integrity check and no user changes carried over; copying cost 286 ms for 42 files and 0.31 MB; (3) the same for the headless engine, not measured. Neither option was adopted. The 4 s open target is met for this small warm case only at the 3.07 s session and missed at 4.5 s today.
- Not measured: cold cache, 4 GB hardware, large documents, antivirus effects.

## 2026-12-03: API latency, generation, firewall check (development machine, uncontrolled load)
i5-1235U, 7.7 GB, Windows 11, Python 3.14.10, LibreOffice 26.8.3.1; temporary data on D:. One sequential client, one run. Not a reference machine; no comparison with the 2026-11 baselines is claimed. Raw output: `reports/perf-20261203/`.

| Measurement | n | p50 ms | p95 ms | p99 ms | Target (p95) |
|---|---|---|---|---|---|
| Health | 200 | 5.5 | 22.7 | 30.1 | 30 |
| Recent documents (empty list) | 200 | 9.5 | 31.4 | 35.2 | 200 |
| Job list | 200 | 10.7 | 32.0 | 35.5 | 100 |
| System resources | 200 | 36.4 | 64.6 | 81.4 | 100 |
| Engine state, cached firewall answer | 200 | 5.7 | 26.5 | 30.8 | 100 |
| **Firewall query, uncached (no rules installed)** | 10 | **6334.6** | **7151.5** | 7151.5 | 100: **MISSED** |
| Generate: submit (202) | 10 | 26.4 | 62.6 | 62.6 | 200 |
| Generate: finished DOCX, 101 paragraphs | 10 | 10778.3 | 26612.6 | 26612.6 | 2000 (template generation): **MISSED** |
| Job submit (database backup) | 200 | 39.7 | 68.7 | 77.7 | 200 |
| Backend start to ready | 20 | 65 | 116 | - | - |

Instrumentation overhead: +0.107 ms p50 per request (5000 requests per variant).

- The firewall query is spent loading Windows' NetSecurity module (about 0.8 to 2.2 s) and `Get-NetFirewallRule` (about 1.7 to 2.3 s) in a standalone timing; inside the service it was slower. It runs at the first screen load and before each creation (30 s cache). It made the screen's 5 s wait expire ("could not be checked"); the screen now waits 30 s. **The query was not changed**: a faster one must first be shown equivalent against installed rules on a test VM.
- Generation cost is dominated by starting a fresh headless engine with a new profile.
- NOT RUN today: desktop startup, process-tree RSS, cold start, 4 GB and 16 GB machines, Locust, soak.

## 2026-12-03: simultaneous network-protection checks (before and after)
`benchmarks\netguard_concurrency.py 6 4`: six rounds, four callers asking at once on a new guard, real read-only query, no rules installed, developer machine with uncontrolled load. Raw output: `reports/perf-20261203b/`.

| | median s | max s | PowerShell queries per round |
|---|---|---|---|
| Before | 5.98 | 7.28 | 4 |
| After: callers share one running query | 3.74 | 5.73 | 1 |

The query, its checks and the 30 s cache are unchanged. A single uncached query is **still far over target**; replacing it needs proof of equivalence against installed rules on a test VM. Not changed today: LibreOffice start and new-profile cost (a profile template needs security review), application startup, memory, database queries.

## 2026-12-31: packaged application on an Apple M1 (development machine)
MacBook with Apple M1, 8 GB, macOS 27.3, on battery, other programs open. Build `Innovative-Office-AI-Performance-arm64.dmg`. Scripts: `scripts/qa/macos_performance.py`, `scripts/qa/macos_editor_window.py --perf`, `benchmarks/api_latency.py`. Raw output: `reports/perf-20261231/`.

| Measurement | n | p50 | p95 | Target |
|---|---|---|---|---|
| Warm start, process start to the dashboard's first answer | 20 | 1.01 s | 1.02 s | 3 s |
| Cold start, application files dropped from the file cache | 8 | 1.19 s | 1.21 s | 6 s |
| First start of a new copy, macOS checks every file | 2 | 9.1 s | 9.5 s | none set |
| Changing module, 8 pages five times, painted | 40 | 33 ms | 35 ms | 300 ms |
| Letter to picture, short text, painted | 40 | 71 ms | 81 ms | 100 ms |
| Letter to picture, 900 lines, painted | 30 | 83 ms | 100 ms | 100 ms |
| Page up or down, 900 lines, painted | 20 | 83 ms | 84 ms | none set |
| Open 189 pages of text | 3 | 2.5 s | 2.5 s | 4 s |
| Open 40,000 cells | 3 | 1.1 s | 1.1 s | 4 s |
| Open 30 slides | 3 | 1.0 s | 1.0 s | 4 s |
| Save those documents | 9 | 89 to 154 ms | 158 ms | none set |
| API: health, recent, jobs, resources, engine | 200 each | 0.4 to 4.3 ms | 4.7 ms at most | 100 ms |

- At rest for 30 s: 0.54% of one core, `top` power figure 0.5. Memory 171 MB, 287 MB with its WebKit processes (shared pages counted twice). Application 1.1 GB on disk, a new data folder 0.1 MB.
- Memory after 24 documents opened and closed: flat at 107 MB. Before the fix it reached 340 MB in Writer.
- First document of a session: 4.4 s before, about 1.1 s now for an empty one. The very first document of a newly installed copy took 9 s once, while macOS checked the engine.
- The painted rows ran on the build before the last memory fix. On the final build the screen was locked, nothing was painted, and the same steps up to layout were not slower.
- NOT RUN: restart of the Mac, battery run-down, Intel Mac, 4 GB machine, hours of continuous use, network folders.
