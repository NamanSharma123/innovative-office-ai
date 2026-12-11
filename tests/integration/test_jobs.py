"""Job states, limits, cancellation races, recovery and real worker processes (TEST-JOB-01)."""

import json
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import psutil
import pytest
from django.utils import timezone

from core import memory_budget as resources
from core.private_dirs import ensure_private_directory
from jobs import database
from jobs.manager import MAX_HISTORY, IdempotencyConflict, JobManager, QueueFull, default_process_workers
from jobs.models import Job, JobState
from jobs.registry import JobContext, JobFailed, JobKind

TESTS_ROOT = Path(__file__).resolve().parents[1]
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: process jobs are Windows-only so far")


class Gate:
    """A thread job that runs until released or stopped."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.started: list[str] = []

    def run(self, context: JobContext) -> dict[str, Any]:
        self.started.append(context.job_id)
        context.progress(40)
        while not self.release.wait(0.01):
            context.check()
        return {"done": True}


def coded_failure(_: JobContext) -> dict[str, Any]:
    raise JobFailed("expected_failure")


def bug(_: JobContext) -> dict[str, Any]:
    raise RuntimeError(r"C:\private\secret document text")


def process_kind(name: str, timeout: float = 60, memory: int = 512 * 1024 * 1024) -> JobKind:
    return JobKind(
        name, timeout, target=f"jobs_targets:{name}", memory_limit_bytes=memory, python_paths=(TESTS_ROOT,)
    )


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[Path]:
    folder = ensure_private_directory(tmp_path / "db")
    path = database.open_database(folder)
    yield path
    database.configure(None)


@pytest.fixture
def gate() -> Gate:
    return Gate()


@pytest.fixture
def make(storage: Path, tmp_path: Path, gate: Gate) -> Iterator[Callable[..., JobManager]]:
    temp = ensure_private_directory(tmp_path / "tmp")
    managers: list[JobManager] = []

    def build(*kinds: JobKind, start: bool = True, **options: Any) -> JobManager:
        defaults = [
            JobKind("gate", 60, handler=gate.run),
            JobKind("quick", 60, handler=lambda context: {"ok": True}),
            JobKind("coded", 60, handler=coded_failure),
            JobKind("bug", 60, handler=bug),
            JobKind("slow", 0.2, handler=gate.run),
        ]
        # These tests are about job states, not about this computer's memory: admission has its own test.
        options.setdefault("memory_snapshot", lambda: snapshot_with(60_000, 128))
        manager = JobManager([*defaults, *kinds], temp, **options)
        managers.append(manager)
        if start:
            manager.start()
        return manager

    yield build
    gate.release.set()
    for manager in managers:
        assert manager.stop()


def wait_for(job_id: str, *states: JobState, timeout: float = 30) -> Job:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = Job.objects.get(pk=job_id)
        if job.state in states:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job stayed {Job.objects.get(pk=job_id).state}")


def finished(job_id: str) -> Job:
    return wait_for(job_id, JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED)


def test_success_and_failures_record_fixed_codes(make: Callable[..., JobManager]) -> None:
    manager = make()
    done = finished(manager.submit("quick").pk)
    assert (done.state, done.progress, done.result, done.error_code) == (JobState.SUCCEEDED, 100, {"ok": True}, "")
    assert done.started_at and done.finished_at and done.created_at <= done.started_at <= done.finished_at
    coded = finished(manager.submit("coded").pk)
    assert (coded.state, coded.error_code, coded.result) == (JobState.FAILED, "expected_failure", None)
    unexpected = finished(manager.submit("bug").pk)
    assert unexpected.error_code == "job_error"
    with pytest.raises(ValueError):
        manager.submit("jobs_targets:succeed")


def test_running_cancel_is_requested_then_confirmed(make: Callable[..., JobManager], gate: Gate) -> None:
    manager = make()
    job = manager.submit("gate")
    running = wait_for(job.pk, JobState.RUNNING)
    deadline = time.monotonic() + 5
    while Job.objects.get(pk=job.pk).progress != 40 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert Job.objects.get(pk=running.pk).progress == 40
    requested = manager.cancel(job.pk)
    assert requested is not None and requested.cancel_requested
    assert finished(job.pk).state == JobState.CANCELLED
    again = manager.cancel(job.pk)
    assert again is not None and again.state == JobState.CANCELLED
    assert manager.cancel("0" * 32) is None


def test_queue_is_bounded_and_queued_jobs_cancel_at_once(make: Callable[..., JobManager], gate: Gate) -> None:
    manager = make(thread_workers=1, max_queued=3)
    first = manager.submit("gate")
    wait_for(first.pk, JobState.RUNNING)
    queued = [manager.submit("gate") for _ in range(3)]
    with pytest.raises(QueueFull):
        manager.submit("gate")
    cancelled = manager.cancel(queued[1].pk)
    assert cancelled is not None and cancelled.state == JobState.CANCELLED and cancelled.started_at is None
    time.sleep(0.3)
    assert gate.started == [first.pk], "only one worker may run"
    gate.release.set()
    assert [finished(job.pk).state for job in (first, queued[0], queued[2])] == [JobState.SUCCEEDED] * 3
    assert queued[1].pk not in gate.started


def test_idempotency_returns_the_same_job_even_concurrently(make: Callable[..., JobManager]) -> None:
    manager = make(start=False)
    results: list[str] = []

    def submit() -> None:
        results.append(manager.submit("quick", idempotency_key="same-key-123").pk)
        database.connections["default"].close()

    threads = [threading.Thread(target=submit) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 8 and len(set(results)) == 1 and Job.objects.count() == 1
    with pytest.raises(IdempotencyConflict):
        manager.submit("coded", idempotency_key="same-key-123")


def test_cancel_racing_completion_ends_in_exactly_one_final_state(make: Callable[..., JobManager]) -> None:
    manager = make()
    jobs = [manager.submit("quick") for _ in range(30)]
    for job in jobs:
        manager.cancel(job.pk)
    states = {finished(job.pk).state for job in jobs}
    assert states <= {JobState.SUCCEEDED, JobState.CANCELLED}
    for job in Job.objects.all():
        assert (job.result is not None) == (job.state == JobState.SUCCEEDED)


def test_timeout_fails_the_job(make: Callable[..., JobManager]) -> None:
    manager = make()
    job = finished(manager.submit("slow").pk)
    assert (job.state, job.error_code) == (JobState.FAILED, "timeout")


def test_shutdown_interrupts_running_and_keeps_queued_for_restart(
    make: Callable[..., JobManager], gate: Gate
) -> None:
    first_run = make(thread_workers=1)
    running = first_run.submit("gate")
    wait_for(running.pk, JobState.RUNNING)
    waiting = first_run.submit("quick")
    assert first_run.stop()
    interrupted = Job.objects.get(pk=running.pk)
    assert (interrupted.state, interrupted.error_code) == (JobState.FAILED, "interrupted")
    assert Job.objects.get(pk=waiting.pk).state == JobState.QUEUED
    make()
    assert finished(waiting.pk).state == JobState.SUCCEEDED


def test_recovery_after_a_crash(make: Callable[..., JobManager], tmp_path: Path) -> None:
    """State a killed process leaves behind: running rows and a work folder."""
    old = timezone.now() - timedelta(minutes=5)
    rows = {
        "a" * 32: ("quick", JobState.RUNNING, False),
        "b" * 32: ("quick", JobState.RUNNING, True),
        "c" * 32: ("retired_kind", JobState.QUEUED, False),
    }
    for job_id, (kind, state, cancel) in rows.items():
        Job.objects.create(id=job_id, kind=kind, state=state, cancel_requested=cancel, created_at=old)
    leftover = tmp_path / "tmp" / f"job-{'a' * 32}"
    unrelated = tmp_path / "tmp" / "keep"
    ensure_private_directory(tmp_path / "tmp")
    leftover.mkdir()
    unrelated.mkdir()
    staged = [tmp_path / "tmp" / f"{prefix}-{'a' * 32}" for prefix in ("pdf", "ocr", "translate")]
    for folder in staged:
        folder.mkdir()
        (folder / "result.json").write_text("x", encoding="utf-8")
    (leftover / "document.tmp").write_text("x", encoding="utf-8")
    manager = make(start=False)
    assert manager.start() == 2
    assert not any(folder.exists() for folder in staged)
    results = {job.pk[0]: (job.state, job.error_code) for job in Job.objects.all()}
    assert results == {
        "a": (JobState.FAILED, "interrupted"),
        "b": (JobState.CANCELLED, ""),
        "c": (JobState.FAILED, "unknown_kind"),
    }
    assert not leftover.exists() and unrelated.exists()


def test_history_is_pruned_but_active_jobs_are_kept(make: Callable[..., JobManager]) -> None:
    old = timezone.now() - timedelta(days=1)
    Job.objects.bulk_create(
        [
            Job(id=f"{index:032x}", kind="quick", state=JobState.SUCCEEDED, created_at=old)
            for index in range(MAX_HISTORY + 20)
        ],
        batch_size=100,
    )
    manager = make()
    newest = finished(manager.submit("quick").pk)
    deadline = time.monotonic() + 5
    while Job.objects.count() > MAX_HISTORY and time.monotonic() < deadline:
        time.sleep(0.02)
    assert Job.objects.count() == MAX_HISTORY and Job.objects.filter(pk=newest.pk).exists()


def test_job_metrics_use_bounded_labels(make: Callable[..., JobManager]) -> None:
    from core import metrics

    manager = make()
    job = finished(manager.submit("quick").pk)
    time.sleep(0.1)
    text = metrics.exposition().decode()
    for name in ("office_job_queue_wait_seconds", "office_job_duration_seconds", "office_jobs_total",
                 "office_jobs_queued", "office_workers_active"):
        assert name in text
    assert 'office_jobs_total{outcome="succeeded",type="quick"}' in text
    assert job.pk not in text


def test_worker_count_is_conservative() -> None:
    assert default_process_workers(4 * 1024**3) == 1
    assert default_process_workers(int(7.7 * 1024**3)) == 2


# Real worker processes


def alive(pids: list[int]) -> list[int]:
    processes = []
    for pid in pids:
        try:
            processes.append(psutil.Process(pid))
        except psutil.NoSuchProcess:
            continue
    _, still = psutil.wait_procs(processes, timeout=10)
    return [process.pid for process in still]


@windows_only
def test_process_job_runs_isolated_with_a_private_clean_environment(
    make: Callable[..., JobManager], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONSTARTUP", r"C:\evil.py")
    monkeypatch.setenv("IOAI_SECRET_VALUE", "do-not-inherit")
    manager = make(process_kind("succeed"))
    job = finished(manager.submit("succeed", {"value": "रिपोर्ट"}).pk)
    assert job.state == JobState.SUCCEEDED, job.error_code
    workdir = tmp_path / "tmp" / f"job-{job.pk}"
    assert job.result == {
        "temp": str(workdir), "cwd": str(workdir), "leaked": [], "database_imported": False, "echo": "रिपोर्ट",
    }
    assert not workdir.exists()


@windows_only
@pytest.mark.parametrize(
    ("name", "code"),
    [("fail", "synthetic_failure"), ("unexpected", "job_error"), ("crash", "worker_crashed"),
     ("flood", "worker_protocol")],
)
def test_process_failures_are_contained(
    make: Callable[..., JobManager], tmp_path: Path, name: str, code: str
) -> None:
    manager = make(process_kind(name))
    job = finished(manager.submit(name).pk)
    assert (job.state, job.error_code) == (JobState.FAILED, code)
    assert "private" not in json.dumps([job.error_code, job.result])
    assert list((tmp_path / "tmp").iterdir()) == []


@windows_only
def test_memory_limit_is_enforced_by_the_operating_system(make: Callable[..., JobManager]) -> None:
    manager = make(process_kind("exhaust_memory", memory=256 * 1024 * 1024))
    job = finished(manager.submit("exhaust_memory").pk)
    assert job.state == JobState.FAILED
    assert job.error_code in {"out_of_memory", "worker_crashed"}


@windows_only
@pytest.mark.parametrize("how", ["cancel", "timeout", "shutdown"])
def test_the_whole_process_tree_ends(make: Callable[..., JobManager], tmp_path: Path, how: str) -> None:
    timeout = 6 if how == "timeout" else 60
    manager = make(process_kind("hang_with_child", timeout=timeout))
    pid_file = tmp_path / "pids.json"
    job = manager.submit("hang_with_child", {"pid_file": str(pid_file)})
    deadline = time.monotonic() + 30
    while not (pid_file.is_file() and pid_file.read_text(encoding="utf-8").endswith("]")):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    pids = json.loads(pid_file.read_text(encoding="utf-8"))
    if how == "cancel":
        manager.cancel(job.pk)
    elif how == "shutdown":
        assert manager.stop()
    final = finished(job.pk)
    expected = {
        "cancel": (JobState.CANCELLED, ""),
        "timeout": (JobState.FAILED, "timeout"),
        "shutdown": (JobState.FAILED, "interrupted"),
    }[how]
    assert (final.state, final.error_code) == expected
    assert alive(pids) == []
    assert list((tmp_path / "tmp").iterdir()) == []


def snapshot_with(available_mb: int, total_gb: int = 8) -> resources.Snapshot:
    return resources.Snapshot(total_gb * 1024**3, available_mb * 1024**2, None, 0.0)


@windows_only
def test_a_process_job_that_does_not_fit_waits_then_fails_clearly_and_one_that_fits_runs(
    make: Callable[..., JobManager]
) -> None:
    """TEST-JOB-20: memory admission for process jobs. Nothing is started below the reserve; nothing is closed."""
    # 8 GB computer: reserve 512 MB. 700 MB available leaves 188 MB: a 512 MB job cannot start.
    available = [700]
    manager = make(process_kind("succeed"), memory_snapshot=lambda: snapshot_with(available[0]), defer_seconds=0.6)
    waiting = manager.submit("succeed", {"value": "x"})
    time.sleep(0.4)
    assert Job.objects.get(pk=waiting.pk).state == JobState.QUEUED
    assert manager.deferred_for_memory() == [waiting.pk]
    failed = finished(waiting.pk)
    assert (failed.state, failed.error_code) == (JobState.FAILED, "not_enough_memory")
    assert manager.deferred_for_memory() == []
    # A thread job needs no admission, even when memory is short.
    assert finished(manager.submit("quick").pk).state == JobState.SUCCEEDED
    # With room, the same kind runs normally.
    available[0] = 4000
    assert finished(manager.submit("succeed", {"value": "x"}).pk).state == JobState.SUCCEEDED
