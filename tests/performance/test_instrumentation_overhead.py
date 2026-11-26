"""Smoke bound on instrumentation cost. Measurements are recorded by the benchmark script, not here."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Deliberately loose so that shared machines do not cause false failures; it catches gross regressions only.
MAX_ADDED_P50_MS = 2.0


def test_instrumentation_overhead_stays_small() -> None:
    """TEST-OBS-04"""
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, str(ROOT / "benchmarks/instrumentation_overhead.py"), "500"],
        capture_output=True, text=True, check=True, timeout=120,
    )
    data = json.loads(result.stdout.strip().splitlines()[-1])
    assert data["requests_per_variant"] == 500
    assert data["p50_added_ms"] < MAX_ADDED_P50_MS, data
