"""Read endpoints and DOCX generation over real loopback HTTP, one sequential client. Not a load test.

Usage: .venv\\Scripts\\python.exe benchmarks\\api_latency.py [samples] [generations]
Generation uses the real LibreOffice engine in a controlled harness: the save dialog is replaced, the editor is not
started, and network protection is declared verified because none is installed. The firewall query is timed as the
product really runs it, uncached.
"""

import http.client
import json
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


def report(name: str, values: list[float]) -> None:
    print(f"{name}: n={len(values)} p50={percentile(values, 0.5):.1f}ms p95={percentile(values, 0.95):.1f}ms "
          f"p99={percentile(values, 0.99):.1f}ms max={max(values):.1f}ms")


def main() -> int:
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    generations = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    import django

    django.setup()
    from core import document_views
    from engine import views as engine_views
    from engine.netguard import NetworkProtection
    from ioai_launcher.server import LocalServer

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        server = LocalServer(Path(folder) / "data")
        session = server.start()
        connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=200)
        headers = {"Authorization": f"Bearer {session.token}"}
        post = {**headers, "Origin": session.origin, "Content-Type": "application/json"}

        def call(method: str, path: str, body: object = None) -> tuple[float, int, dict[str, object]]:
            started = time.perf_counter_ns()
            connection.request(method, path, body=None if body is None else json.dumps(body),
                               headers=post if method == "POST" else headers)
            response = connection.getresponse()
            data = json.loads(response.read())
            return (time.perf_counter_ns() - started) / 1e6, response.status, data

        try:
            service = engine_views._service
            if service is None:
                raise RuntimeError("the document service did not start")
            queries = []
            for _ in range(10):
                started = time.perf_counter_ns()
                state = service.network_guard.status(refresh=True).state
                queries.append((time.perf_counter_ns() - started) / 1e6)
            print(f"network protection on this machine: {state}")
            report("firewall query, uncached", queries)
            for _ in range(20):
                call("GET", "/api/v1/health/")
            for name, path in (("health", "health/"), ("recent", "documents/recent/"), ("jobs", "jobs/"),
                               ("resources", "system/resources/"), ("engine (cached check)", "engine/")):
                values = []
                for _ in range(samples):
                    elapsed, status, _data = call("GET", f"/api/v1/{path}")
                    if status != 200:
                        raise RuntimeError(f"unexpected status {status}")
                    values.append(elapsed)
                report(name, values)
            if generations and service.engine.state == "available":
                service._launcher = lambda *_: None
                service.network_protection = lambda: NetworkProtection("protected")  # type: ignore[method-assign]
                submits, totals = [], []
                for index in range(generations):
                    target = Path(folder) / f"generated-{index}.docx"
                    document_views.set_save_picker(lambda _suffix, chosen=target: str(chosen))
                    started = time.perf_counter_ns()
                    elapsed, status, data = call(
                        "POST", "/api/v1/generate/document/", {"title": "Benchmark", "body": "सूचना line\n" * 100}
                    )
                    if status != 202:
                        raise RuntimeError(f"unexpected status {status}")
                    submits.append(elapsed)
                    while True:
                        _, _, job = call("GET", f"/api/v1/jobs/{data['job_id']}/")
                        if job["state"] not in ("queued", "running"):
                            break
                        time.sleep(0.05)
                    if job["state"] != "succeeded":
                        raise RuntimeError(f"generation {job['state']} {job['error_code']}")
                    totals.append((time.perf_counter_ns() - started) / 1e6)
                report("generate submit", submits)
                report("generate to finished DOCX (101 paragraphs)", totals)
        finally:
            document_views.set_save_picker(None)
            connection.close()
            print(f"clean_shutdown={server.stop()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
