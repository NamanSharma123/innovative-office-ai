"""Orphan prevention with real process trees."""

import json
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from ioai_launcher.app_dirs import cache_directory, data_directory, log_directory, temporary_directory
from ioai_launcher.process_group import ProcessGroup, UnsupportedPlatformError

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: process groups are Windows-only so far")

# A worker that starts its own child, reports both process IDs and then waits.
TREE = (
    "import os,subprocess,sys,time,json,pathlib;"
    "child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);"
    "pathlib.Path(sys.argv[1]).write_text(json.dumps([os.getpid(),child.pid]));"
    "time.sleep(120)"
)


def read_pids(path: Path) -> list[int]:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if path.is_file() and path.read_text().endswith("]"):
            return list(json.loads(path.read_text()))
        time.sleep(0.05)
    raise AssertionError("worker tree did not report")


def all_gone(processes: list[psutil.Process]) -> bool:
    _, alive = psutil.wait_procs(processes, timeout=15)
    for process in alive:
        process.kill()
    return not alive


def test_close_kills_worker_and_grandchild(tmp_path: Path) -> None:
    """TEST-LAUNCH-08"""
    group = ProcessGroup()
    pid_file = tmp_path / "pids.json"
    group.spawn([sys.executable, "-c", TREE, str(pid_file)])
    processes = [psutil.Process(pid) for pid in read_pids(pid_file)]
    group.close()
    assert all_gone(processes)


def test_hard_killed_supervisor_leaves_no_orphans(tmp_path: Path) -> None:
    """TEST-LAUNCH-08: simulates a launcher crash."""
    pid_file = tmp_path / "pids.json"
    supervisor_code = (
        "import sys,time;sys.path.insert(0,sys.argv[1]);"
        "from ioai_launcher.process_group import ProcessGroup;"
        "g=ProcessGroup();g.spawn([sys.executable,'-c',sys.argv[2],sys.argv[3]]);time.sleep(120)"
    )
    supervisor = subprocess.Popen(  # noqa: S603 - fixed argument list
        [sys.executable, "-c", supervisor_code, str(ROOT / "apps/desktop"), TREE, str(pid_file)]
    )
    try:
        processes = [psutil.Process(pid) for pid in read_pids(pid_file)]
        # TerminateProcess: no cleanup code runs in the supervisor.
        supervisor.kill()
        supervisor.wait(timeout=15)
        assert all_gone(processes)
    finally:
        if supervisor.poll() is None:
            supervisor.kill()


def test_shells_and_closed_groups_are_refused() -> None:
    """TEST-LAUNCH-08"""
    group = ProcessGroup()
    with pytest.raises(ValueError):
        group.spawn("cmd /c echo x")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        group.spawn([sys.executable, "-V"], shell=True)  # noqa: S604 - proves refusal
    group.close()
    group.close()
    with pytest.raises(RuntimeError):
        group.spawn([sys.executable, "-V"])


def test_other_platforms_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-LAUNCH-08"""
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(UnsupportedPlatformError):
        ProcessGroup()


def test_data_directory_per_platform(tmp_path: Path) -> None:
    """TEST-LAUNCH-07"""
    assert data_directory("win32", {"LOCALAPPDATA": str(tmp_path)}) == tmp_path / "InnovativeOfficeAI"
    for bad in ({}, {"LOCALAPPDATA": "relative"}):
        with pytest.raises(RuntimeError):
            data_directory("win32", bad)
    assert data_directory("darwin", {}).parts[-3:] == ("Library", "Application Support", "InnovativeOfficeAI")
    assert cache_directory("darwin", {}).parts[-3:] == ("Library", "Caches", "InnovativeOfficeAI")
    assert log_directory("darwin", {}).parts[-3:] == ("Library", "Logs", "InnovativeOfficeAI")
    assert temporary_directory("darwin", {}).parts[-4:] == ("Library", "Caches", "InnovativeOfficeAI", "tmp")
    assert data_directory("linux", {"XDG_DATA_HOME": "/srv/data"}).as_posix() == "/srv/data/innovative-office-ai"
    assert data_directory("linux", {"XDG_DATA_HOME": "relative"}).parts[-3:] == (
        ".local", "share", "innovative-office-ai")
