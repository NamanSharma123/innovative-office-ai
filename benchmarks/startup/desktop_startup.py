"""Desktop startup: new process to a ready dashboard, in the real window (source build, warm file cache).

Usage: .venv\\Scripts\\python.exe benchmarks\\startup\\desktop_startup.py [runs]
One warm-up run is discarded. Each run uses a new WebView2 profile, as the product does. Includes a small
harness overhead (readiness is polled every 20 ms). Opens and closes the window once per run.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def nearest_rank(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def one_run(work: Path, index: int) -> dict[str, float]:
    report_path = work / f"report-{index}.json"
    environment = {
        **os.environ,
        "IOAI_HARNESS_QUICK": "1",
        "PYTHONPATH": os.pathsep.join([str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")]),
    }
    started = time.time()
    subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, str(ROOT / "tests/native/desktop_harness.py"), str(work / "data"),
         str(ROOT / "apps/frontend/dist"), str(work / "out"), str(report_path)],
        env=environment, check=True, timeout=120, capture_output=True,
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report_path.unlink()
    if "error" in report:
        raise RuntimeError(report["error"])
    timings = report["timings_ms"]
    tree = report["process_tree"]
    return {
        "process_to_ready_ms": (report["ready_epoch"] - started) * 1000,
        "server_ready_ms": timings["server_ready"],
        "window_shown_ms": timings["window_shown"],
        "page_loaded_ms": timings["page_loaded"],
        "dashboard_ready_ms": timings["dashboard_ready"],
        "tree_rss_sum_mb": sum(row["rss"] or 0 for row in tree) / 1024**2,
        "tree_uss_sum_mb": sum(row["uss"] or 0 for row in tree) / 1024**2,
        "processes": len(tree),
    }


def main() -> int:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        one_run(work, 0)
        samples = [one_run(work, index) for index in range(1, runs + 1)]
    print(json.dumps({"samples": samples}))
    print(f"runs={runs}")
    for key in samples[0]:
        values = [sample[key] for sample in samples]
        print(f"{key}: min={min(values):.0f} p50={nearest_rank(values, 0.5):.0f} "
              f"p95={nearest_rank(values, 0.95):.0f} max={max(values):.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
