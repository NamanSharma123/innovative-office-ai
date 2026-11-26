"""Repeats `python -m ioai_launcher --check` in new processes (backend only; no window, no UI).

Usage: .venv\\Scripts\\python.exe benchmarks\\startup\\backend_startup.py [RUNS]
Runs are consecutive on a machine with warm file caches, so none is a cold start.
"""

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/backend"))

from core.metrics import percentile  # noqa: E402


def main(runs: int) -> dict[str, object]:
    paths = os.pathsep.join([str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")])
    environment = {**os.environ, "PYTHONPATH": paths}
    ready_ms: list[float] = []
    wall_ms: list[float] = []
    with tempfile.TemporaryDirectory(prefix="ioai-startup-") as data:
        command = [sys.executable, "-m", "ioai_launcher", "--check", "--data-dir", data]
        subprocess.run(command, env=environment, capture_output=True, check=True, timeout=60)  # noqa: S603
        for _ in range(runs):
            started = time.perf_counter_ns()
            result = subprocess.run(  # noqa: S603
                command, env=environment, capture_output=True, text=True, check=True, timeout=60
            )
            wall_ms.append((time.perf_counter_ns() - started) / 1e6)
            ready_ms.append(json.loads(result.stdout)["startup_seconds"] * 1000)
    summary: dict[str, object] = {"python": platform.python_version(), "runs": runs, "discarded_warmup_runs": 1}
    for name, values in (("server_start_to_ready_ms", ready_ms), ("process_wall_ms", wall_ms)):
        ordered = sorted(values)
        summary[name] = {"min": round(ordered[0]), "p50": round(percentile(ordered, 0.5)),
                         "p95": round(percentile(ordered, 0.95)), "max": round(ordered[-1])}
    return summary


if __name__ == "__main__":
    print(json.dumps(main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)))
