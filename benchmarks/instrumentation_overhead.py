"""Measures the in-process cost of PerformanceMiddleware (no socket, one thread).

Usage: .venv\\Scripts\\python.exe benchmarks\\instrumentation_overhead.py [REQUESTS_PER_VARIANT]
Alternates batches of the same authenticated health request with and without the middleware.
"""

import io
import json
import os
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend"))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"

import django  # noqa: E402

django.setup()

from django.core.handlers.wsgi import WSGIHandler  # noqa: E402
from django.test import override_settings  # noqa: E402

from core import runtime  # noqa: E402
from core.metrics import percentile  # noqa: E402

GUARD = "core.security_middleware.LoopbackGuardMiddleware"
PERFORMANCE = "core.performance_middleware.PerformanceMiddleware"
BATCH = 100
WARMUP = 200


def handler_with(middleware: list[str]) -> WSGIHandler:
    with override_settings(MIDDLEWARE=middleware):
        return WSGIHandler()


def run(handler: WSGIHandler, session: runtime.Session, count: int) -> list[float]:
    samples = []
    for _ in range(count):
        environ = {
            "REQUEST_METHOD": "GET", "PATH_INFO": "/api/v1/health/", "QUERY_STRING": "", "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": str(session.port), "HTTP_HOST": session.authority, "wsgi.input": io.BytesIO(),
            "wsgi.url_scheme": "http", "HTTP_AUTHORIZATION": f"Bearer {session.token}",
        }
        statuses: list[str] = []

        def start_response(status, headers, exc_info=None, into=statuses):  # type: ignore[no-untyped-def]
            into.append(status)

        started = time.perf_counter_ns()
        body = b"".join(handler(environ, start_response))
        samples.append((time.perf_counter_ns() - started) / 1e6)
        if statuses[0] != "200 OK" or not body:
            raise RuntimeError(f"unexpected response {statuses}")
    return samples


def measure(requests: int) -> dict[str, object]:
    session = runtime.Session(port=50999, token=runtime.new_token())
    runtime.configure(session)
    try:
        variants = {"baseline": handler_with([GUARD]), "instrumented": handler_with([PERFORMANCE, GUARD])}
        samples: dict[str, list[float]] = {name: [] for name in variants}
        for handler in variants.values():
            run(handler, session, WARMUP)
        for index in range(requests // BATCH):
            order = list(variants) if index % 2 == 0 else list(reversed(variants))
            for name in order:
                samples[name] += run(variants[name], session, BATCH)
    finally:
        runtime.configure(None)
    result: dict[str, object] = {
        "python": platform.python_version(), "platform": platform.platform(), "warmup": WARMUP,
        "requests_per_variant": len(samples["baseline"]),
    }
    for name, values in samples.items():
        ordered = sorted(values)
        result[name] = {f"p{p}_ms": round(percentile(ordered, p / 100), 4) for p in (50, 95, 99)}
    result["p50_added_ms"] = round(result["instrumented"]["p50_ms"] - result["baseline"]["p50_ms"], 4)  # type: ignore[index]
    return result


if __name__ == "__main__":
    print(json.dumps(measure(int(sys.argv[1]) if len(sys.argv) > 1 else 5000)))
