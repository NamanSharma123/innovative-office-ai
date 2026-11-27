"""In-process metrics with bounded labels (V3-METRICS). Nothing listens or leaves the machine here.

Prometheus histograms feed the optional engineering exposition; a bounded sample window gives local
p50/p95/p99 for diagnostics, which histogram buckets cannot give exactly.
"""

import math
import threading
from collections import deque

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0)
WINDOW_SIZE = 1000
MAX_SERIES = 100
METHODS = frozenset({"GET", "HEAD", "POST"})
UNMATCHED = "unmatched"
OVERFLOW = "other"

REGISTRY = CollectorRegistry()
HTTP_DURATION = Histogram(
    "office_http_request_duration_seconds", "Server processing time.", ["route", "method", "status_class"],
    buckets=BUCKETS, registry=REGISTRY,
)
HTTP_REQUESTS = Counter(
    "office_http_requests_total", "HTTP requests.", ["route", "method", "status_class"], registry=REGISTRY
)
HTTP_RESPONSE_BYTES = Counter(
    "office_http_response_bytes_total", "Response payload bytes.", ["route"], registry=REGISTRY
)
DB_DURATION = Histogram("office_db_query_duration_seconds", "Database query time.", buckets=BUCKETS, registry=REGISTRY)
DB_QUERIES = Counter("office_db_queries_total", "Database queries.", registry=REGISTRY)
STARTUP_DURATION = Gauge(
    "office_startup_duration_seconds", "Backend start until first authenticated health response.", registry=REGISTRY
)
JOB_BUCKETS = (*BUCKETS, 120.0, 300.0, 600.0)
JOB_QUEUE_WAIT = Histogram(
    "office_job_queue_wait_seconds", "Time from submission to start.", ["type"], buckets=JOB_BUCKETS, registry=REGISTRY
)
JOB_DURATION = Histogram(
    "office_job_duration_seconds", "Job run time.", ["type", "outcome"], buckets=JOB_BUCKETS, registry=REGISTRY
)
JOBS_TOTAL = Counter("office_jobs_total", "Finished jobs.", ["type", "outcome"], registry=REGISTRY)
JOBS_QUEUED = Gauge("office_jobs_queued", "Jobs waiting to start.", registry=REGISTRY)
WORKERS_ACTIVE = Gauge("office_workers_active", "Jobs running now.", registry=REGISTRY)
PROCESS_RSS = Gauge("office_process_rss_bytes", "Resident memory by process role.", ["role"], registry=REGISTRY)
CPU_RATIO = Gauge("office_cpu_utilization_ratio", "System CPU utilisation from 0 to 1.", registry=REGISTRY)
DISK_FREE = Gauge("office_disk_free_bytes", "Free bytes on the application data volume.", registry=REGISTRY)


def percentile(sorted_values: list[float], fraction: float) -> float:
    """Nearest-rank percentile of a non-empty ascending list."""
    if not sorted_values or not 0 < fraction <= 1:
        raise ValueError("need samples and a fraction in (0, 1]")
    return sorted_values[math.ceil(fraction * len(sorted_values)) - 1]


class LatencyWindow:
    def __init__(self, size: int = WINDOW_SIZE, max_series: int = MAX_SERIES) -> None:
        self._size = size
        self._max_series = max_series
        self._lock = threading.Lock()
        self._series: dict[tuple[str, str], deque[float]] = {}

    def add(self, route: str, method: str, seconds: float) -> None:
        with self._lock:
            key = (route, method)
            if key not in self._series and len(self._series) >= self._max_series:
                key = (OVERFLOW, method)
            self._series.setdefault(key, deque(maxlen=self._size)).append(seconds)

    def summary(self) -> list[dict[str, str | int | float]]:
        with self._lock:
            snapshot = {key: sorted(values) for key, values in self._series.items()}
        return [
            {
                "route": route,
                "method": method,
                "count": len(values),
                **{f"p{p}_ms": round(percentile(values, p / 100) * 1000, 3) for p in (50, 95, 99)},
            }
            for (route, method), values in sorted(snapshot.items())
        ]

    def clear(self) -> None:
        with self._lock:
            self._series.clear()


LATENCY = LatencyWindow()


def record_request(route: str, method: str, status: int, seconds: float, response_bytes: int) -> None:
    method = method if method in METHODS else "OTHER"
    labels = (route, method, f"{status // 100}xx")
    HTTP_DURATION.labels(*labels).observe(seconds)
    HTTP_REQUESTS.labels(*labels).inc()
    HTTP_RESPONSE_BYTES.labels(route).inc(response_bytes)
    LATENCY.add(route, method, seconds)


def exposition() -> bytes:
    return generate_latest(REGISTRY)
