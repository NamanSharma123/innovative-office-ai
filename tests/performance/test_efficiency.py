"""TEST-PERF-01..: work the application must not do. Counts and plans, not timings of this computer."""

import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psutil
import pytest
from django.db import connection

from core import runtime
from ioai_launcher.server import LocalServer
from jobs.models import Job, JobState, RecentFile
from jobs.registry import JobFailed, JobStopped

ROOT = Path(__file__).resolve().parents[2]
HEAVY = ("ctranslate2", "sentencepiece", "numpy", "pypdf", "pypdfium2", "docx", "openpyxl", "pptx", "llama_cpp")


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[LocalServer, runtime.Session]]:
    instance = LocalServer(tmp_path / "data")
    session = instance.start()
    yield instance, session
    assert instance.stop()


def get(session: runtime.Session, path: str) -> tuple[int, object]:
    client = http.client.HTTPConnection("127.0.0.1", session.port, timeout=10)
    client.request("GET", path, headers={"Authorization": f"Bearer {session.token}"})
    response = client.getresponse()
    body = json.loads(response.read())
    client.close()
    return response.status, body


def add_jobs(count: int) -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    Job.objects.bulk_create(
        Job(id=f"{n:032x}", kind="database_backup", state=JobState.SUCCEEDED, created_at=start + timedelta(minutes=n))
        for n in range(count)
    )


def test_jobs_come_in_pages_newest_first(server: tuple[LocalServer, runtime.Session]) -> None:
    """TEST-PERF-01"""
    _, session = server
    add_jobs(120)
    pages = [get(session, f"/api/v1/jobs/pages/{n}/")[1] for n in (1, 2, 3, 4)]
    assert [len(page) for page in pages] == [50, 50, 20, 0]  # type: ignore[arg-type]
    assert [row["id"] for page in pages for row in page] == [f"{n:032x}" for n in reversed(range(120))]  # type: ignore[attr-defined]
    assert get(session, "/api/v1/jobs/")[1] == pages[0]
    for bad in ("0", "-1", "100", "1%20", "x"):
        assert get(session, f"/api/v1/jobs/pages/{bad}/")[0] == 404, bad


@pytest.mark.usefixtures("server")
def test_lists_are_read_through_an_index() -> None:
    """TEST-PERF-02: the plan SQLite really chooses, with rows in the tables."""
    add_jobs(200)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    RecentFile.objects.bulk_create(RecentFile(path=f"/x/{n}.docx", name=f"{n}.docx", opened_at=now) for n in range(50))
    plans = {
        "newest jobs": Job.objects.order_by("-created_at", "-pk")[:50],
        "waiting jobs": Job.objects.filter(state=JobState.QUEUED).order_by("created_at"),
        "one file": RecentFile.objects.filter(path="/x/3.docx"),
    }
    for name, query in plans.items():
        plan = query.explain()
        assert "USING" in plan and "INDEX" in plan, (name, plan)
        assert not re.search(r"SCAN \S+$", plan, re.MULTILINE), (name, plan)
    with connection.cursor() as cursor:
        assert cursor.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_list_takes_the_same_number_of_queries_however_long_it_is(
    server: tuple[LocalServer, runtime.Session],
) -> None:
    """TEST-PERF-03"""
    from django.test.utils import CaptureQueriesContext

    from jobs.recent import recent_files
    from jobs.views import JobSerializer

    counts = []
    for total in (1, 60):
        Job.objects.all().delete()
        add_jobs(total)
        with CaptureQueriesContext(connection) as seen:
            JobSerializer(Job.objects.order_by("-created_at")[:50], many=True).data  # noqa: B018 - reads the rows
            recent_files()
        counts.append(len(seen))
    assert counts == [2, 2]


def test_heavy_libraries_and_engines_wait_until_they_are_needed(tmp_path: Path) -> None:
    """TEST-PERF-04: a started service has not loaded them, and has started no other program."""
    code = (
        "import django,json,sys,psutil\ndjango.setup()\nfrom pathlib import Path\n"
        "from ioai_launcher.server import LocalServer\n"
        "s=LocalServer(Path(sys.argv[1]));s.start()\n"
        "print(json.dumps([sorted(sys.modules),len(psutil.Process().children(recursive=True))]));s.stop()"
    )
    result = subprocess.run(  # noqa: S603 - this interpreter and fixed code
        [sys.executable, "-c", code, str(tmp_path / "data")], capture_output=True, text=True, check=True, timeout=60,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path),
             "DJANGO_SETTINGS_MODULE": "config.settings.desktop"},
    )
    modules, children = json.loads(result.stdout.strip().splitlines()[-1])
    assert not set(HEAVY) & set(modules)
    assert children == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="NOT RUN: the Mac sandbox worker")
def test_a_stopped_or_too_large_worker_is_gone_at_once(tmp_path: Path) -> None:
    """TEST-PERF-05: what a worker had loaded (a language model, a document) goes with its process."""
    from jobs import macos_worker
    from jobs.parser_boundary import worker_environment
    from jobs.process_runner import python_command

    work = tmp_path.resolve() / "work"
    work.mkdir(mode=0o700)
    seen: list[int] = []
    original = macos_worker.psutil.Process

    def run(memory: int, stop: threading.Event) -> None:
        # The validator reads its request to the end of the line; without one it waits for ever.
        macos_worker.run(python_command("engine.validator_worker"), worker_environment(work), work, {"path": "none"},
                         memory, stop, time.monotonic() + 30, lambda _: None)

    class Watched(original):  # type: ignore[misc,valid-type]
        def __init__(self, pid: int | None = None) -> None:
            super().__init__(pid)
            seen.append(self.pid)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(macos_worker.psutil, "Process", Watched)
        with pytest.raises(JobFailed, match="out_of_memory"):
            run(1024 * 1024, threading.Event())
        stop = threading.Event()
        threading.Timer(0.02, stop.set).start()
        started = time.monotonic()
        with pytest.raises((JobStopped, JobFailed)):
            run(1024**3, stop)
        assert time.monotonic() - started < 2
    assert len(seen) == 2 and not any(psutil.pid_exists(pid) for pid in seen)


def test_repeated_requests_do_not_grow_the_service(server: tuple[LocalServer, runtime.Session]) -> None:
    """TEST-PERF-06"""
    _, session = server
    add_jobs(200)
    process = psutil.Process()

    def round_trip() -> None:
        for _ in range(150):
            assert get(session, "/api/v1/jobs/")[0] == 200

    for _ in range(5):  # caches and the memory allocator settle first
        round_trip()
    before, threads = process.memory_info().rss, process.num_threads()
    for _ in range(3):
        round_trip()
    assert process.memory_info().rss - before < 8 * 1024**2
    assert process.num_threads() <= threads


def test_new_documents_do_not_pile_up_in_memory(tmp_path: Path) -> None:
    """Each new Writer document starts from a file made here. Python once kept up to 300 MB of finished ones."""
    from engine import mac_documents

    def make(number: int) -> None:
        folder = tmp_path / str(number)
        folder.mkdir()
        mac_documents._source(folder, "writer", "One\nTwo", "heading")

    process = psutil.Process()
    for number in range(5):
        make(number)
    before = process.memory_info().rss
    for number in range(5, 45):
        make(number)
    assert process.memory_info().rss - before < 25 * 1024 * 1024
