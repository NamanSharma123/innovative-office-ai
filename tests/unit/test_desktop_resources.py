"""The sums of the start measurements; the measurements themselves need a real window."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "desktop_resources", Path(__file__).resolve().parents[2] / "scripts/qa/desktop_resources.py")
assert SPEC and SPEC.loader
resources = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(resources)


def launch(start: float, rest: str = "") -> str:
    return f"PASS dashboard 1.0 s\nMEASURED start to dashboard: {start} ms\n{rest}"


REST = "MEASURED processor at rest: 0.4 % of one core\nMEASURED memory growth: -2.0 MB over 30 more visits\n"


def test_the_first_launch_is_not_counted_and_the_slowest_other_decides(capsys: pytest.CaptureFixture[str]) -> None:
    assert resources.summary([launch(9000), launch(1000), launch(2000), launch(1500, REST)]) == []
    assert "start to dashboard: n=3 p50=1500.0 p95=2000.0" in capsys.readouterr().out
    assert resources.summary([launch(1000), launch(1000), launch(3500, REST)]) == [
        "start to dashboard 3500.0 is over 3000"]


def test_a_missing_measurement_is_a_failure() -> None:
    assert resources.summary([launch(1000), launch(1000)]) == [
        "processor at rest was not measured", "memory growth was not measured"]


def test_this_process_has_memory_and_processor_time() -> None:
    assert resources.megabytes() > 1
    assert resources.seconds_used() > 0
