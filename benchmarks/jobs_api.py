"""Authenticated job API latency over real loopback HTTP, one sequential client.

Usage: .venv\\Scripts\\python.exe benchmarks\\jobs_api.py [samples]
Measures submit (POST to 202), listing with history present, and health. Not a load test.
"""

import http.client
import math
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")]
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def main() -> int:
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    import django

    django.setup()
    from ioai_launcher.server import LocalServer

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        server = LocalServer(Path(folder))
        session = server.start()
        connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=30)
        headers = {"Authorization": f"Bearer {session.token}"}
        post = {**headers, "Origin": session.origin, "Content-Type": "application/json"}

        def timed(method: str, path: str) -> tuple[float, int]:
            started = time.perf_counter_ns()
            connection.request(method, path, body="{}" if method == "POST" else None,
                               headers=post if method == "POST" else headers)
            response = connection.getresponse()
            response.read()
            return (time.perf_counter_ns() - started) / 1e6, response.status

        results: dict[str, list[float]] = {"health": [], "job_submit": [], "job_list": []}
        refused = 0
        try:
            for _ in range(20):
                timed("GET", "/api/v1/health/")
            while len(results["job_submit"]) < samples:
                elapsed, status = timed("POST", "/api/v1/system/backup/")
                if status == 429:
                    refused += 1
                    time.sleep(0.05)
                    continue
                if status != 202:
                    raise RuntimeError(f"unexpected status {status}")
                results["job_submit"].append(elapsed)
            for name, path in (("health", "/api/v1/health/"), ("job_list", "/api/v1/jobs/")):
                for _ in range(samples):
                    elapsed, status = timed("GET", path)
                    if status != 200:
                        raise RuntimeError(f"unexpected status {status}")
                    results[name].append(elapsed)
        finally:
            connection.close()
            clean = server.stop()
    print(f"samples={samples} backpressure_429={refused} clean_shutdown={clean}")
    for name, values in results.items():
        print(f"{name}: p50={percentile(values, 0.5):.1f}ms p95={percentile(values, 0.95):.1f}ms "
              f"p99={percentile(values, 0.99):.1f}ms max={max(values):.1f}ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
