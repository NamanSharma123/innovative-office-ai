"""The sums of the start measurements; the measurements themselves need a real window."""

import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/qa"))  # it uses cold_files.py beside it
SPEC = importlib.util.spec_from_file_location(
    "desktop_resources", Path(__file__).resolve().parents[2] / "scripts/qa/desktop_resources.py")
assert SPEC and SPEC.loader
resources = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(resources)


def launch(start: float, rest: str = "") -> str:
    return f"PASS dashboard 1.0 s\nMEASURED start to dashboard: {start} ms\n{rest}"


REST = ("MEASURED processor at rest: 0.4 % of one core\nMEASURED memory growth: -2.0 MB over 30 more visits\n"
        "MEASURED engines at rest: 0.0 x\nMEASURED engines after closing: 0.0 x\n"
        "MEASURED cold start to dashboard: 4000.0 ms\n")


def test_the_first_launch_is_not_counted_and_the_slowest_other_decides(
        capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resources, "OPTIONAL", {"memory kept"})
    assert resources.summary([launch(9000), launch(1000), launch(2000), launch(1500, REST)]) == []
    assert "start to dashboard: n=3 p50=1500.0 p95=2000.0" in capsys.readouterr().out
    assert resources.summary([launch(1000), launch(1000), launch(3500, REST)]) == [
        "start to dashboard 3500.0 is over 3000"]


def test_a_missing_measurement_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resources, "OPTIONAL", {"memory kept"})
    assert resources.summary([launch(1000), launch(1000)]) == [
        "processor at rest was not measured", "memory growth was not measured",
        "cold start to dashboard was not measured", "engines at rest was not measured",
        "engines after closing was not measured"]


def test_memory_still_held_after_collecting_is_required_on_windows_and_has_a_limit(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resources, "OPTIONAL", set())
    assert resources.summary([launch(1000), launch(1000, REST)]) == ["memory kept was not measured"]
    kept = "MEASURED memory kept: {} MB more\n"
    assert resources.summary([launch(1000), launch(1000, REST + kept.format(3.5))]) == []
    assert resources.summary([launch(1000), launch(1000, REST + kept.format(21.0))]) == [
        "memory kept 21.0 is over 20.0"]


def test_a_start_is_not_called_cold_on_a_computer_that_keeps_its_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never on a person's computer, and a refusal is an error, not a silent warm start."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    with pytest.raises(OSError, match="throwaway"):
        resources.cold_files.forget()


def test_an_engine_is_known_by_what_it_was_started_with(monkeypatch: pytest.MonkeyPatch) -> None:
    class Process:
        def __init__(self, *words: str) -> None:
            self.words = list(words)

        def cmdline(self) -> list[str]:
            return self.words

    others = [Process("python", "/me/innovative-office-ai/scripts/qa/linux_editor_window.py", "/me/linux-office"),
              Process("WebKitWebProcess", "7")]
    monkeypatch.setattr(resources, "family", lambda: others)
    assert resources.engines() == 0
    for names, words in ((resources.PROGRAMS, ("/x/ioai-office", "a")),
                         (resources.WORKERS, ("python", "jobs.windows_office")),
                         (resources.WORKERS, ("python", "jobs.linux_office"))):
        monkeypatch.setattr(resources, "HELPERS", names)
        monkeypatch.setattr(resources, "family", lambda words=words: [*others, Process(*words)])
        assert resources.engines() == 1, words
    # On Windows the check itself is given this folder, and was once counted as an engine.
    monkeypatch.setattr(resources, "family", lambda: [Process("python.exe", "--child", "/ioai-office", "start")])
    assert resources.engines() == 0


def test_this_process_has_memory_and_processor_time() -> None:
    assert resources.megabytes() > 1
    assert resources.seconds_used() > 0

def test_a_cold_start_has_a_wider_limit_only_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resources, "OPTIONAL", {"memory kept"})
    assert (15000 if sys.platform == "win32" else 6000) == resources.COLD_LIMIT
    slow = REST.replace("cold start to dashboard: 4000.0", "cold start to dashboard: 9500.0")
    expected: list[str] = [] if sys.platform == "win32" else ["cold start to dashboard 9500.0 is over 6000"]
    assert resources.summary([launch(1000), launch(1000), launch(1000, slow)]) == expected
    worse = REST.replace("cold start to dashboard: 4000.0", "cold start to dashboard: 16000.0")
    assert resources.summary([launch(1000), launch(1000), launch(1000, worse)]) == [
        f"cold start to dashboard 16000.0 is over {resources.COLD_LIMIT}"]
