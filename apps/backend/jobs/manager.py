"""Bounded, persistent job execution (C-ARCH, V3-DB).

Only this process writes job state. Every transition is a conditional update from the expected state, so
cancellation, completion, shutdown and recovery cannot overwrite each other. "Cancel requested" and
"cancelled" are different: the second is recorded only once the work has stopped.
"""

import logging
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from django.db import connections, transaction
from django.utils import timezone

from core import memory_budget as resources
from core import metrics
from core.logging_config import log_event
from jobs.database import retry_on_lock
from jobs.models import ACTIVE_STATES, Job, JobState
from jobs.process_runner import run_process_job
from jobs.registry import JobContext, JobFailed, JobKind, JobStopped

logger = logging.getLogger("ioai.jobs")

MAX_QUEUED = 32
MAX_HISTORY = 200
# A job that needs memory the computer cannot spare waits (it is not started and nothing else is closed). After this
# long it ends with a clear code instead of waiting for ever.
DEFER_SECONDS = 180.0
JOB_ID = re.compile(r"[0-9a-f]{32}")
# Work folders and staging folders of one job. A killed process can leave document content in either.
_WORKDIR = re.compile(r"(?:job|pdf|ocr|translate|assistant|assistant-run)-[0-9a-f]{32}")


class QueueFull(Exception):
    pass


class IdempotencyConflict(Exception):
    pass


def default_process_workers(total_memory_bytes: int) -> int:
    """One CPU-heavy worker below about 8 GB, otherwise two (V3-DB: start conservatively)."""
    return 2 if total_memory_bytes >= 7.5 * 1024**3 else 1


class JobManager:
    def __init__(
        self,
        kinds: Iterable[JobKind],
        temp_root: Path,
        *,
        thread_workers: int = 2,
        process_workers: int = 1,
        max_queued: int = MAX_QUEUED,
        memory_snapshot: Callable[[], resources.Snapshot] = resources.snapshot,
        defer_seconds: float = DEFER_SECONDS,
    ) -> None:
        self.kinds = {kind.name: kind for kind in kinds}
        self.temp_root = temp_root
        self.max_queued = max_queued
        self._capacity = {False: thread_workers, True: process_workers}
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._running: dict[str, tuple[bool, threading.Event, threading.Thread]] = {}
        self._dispatcher: threading.Thread | None = None
        self._snapshot, self._defer_seconds = memory_snapshot, defer_seconds
        # Jobs waiting for memory: first time they could not start.
        self._deferred: dict[str, float] = {}

    # Lifecycle

    def start(self) -> int:
        """Recovers state left by a previous run. Returns the number of interrupted jobs."""
        interrupted = self._recover()
        self._remove_leftover_workdirs()
        self._dispatcher = threading.Thread(target=self._dispatch_loop, name="ioai-jobs", daemon=True)
        self._dispatcher.start()
        return interrupted

    def stop(self, timeout: float = 10.0) -> bool:
        """Queued jobs stay queued for the next start. Running jobs are stopped and recorded as interrupted."""
        self._stopping.set()
        self._wake.set()
        deadline = time.monotonic() + timeout
        if self._dispatcher is not None:
            self._dispatcher.join(timeout)
        with self._lock:
            running = list(self._running.values())
        for _, stop, _thread in running:
            stop.set()
        for _, _stop, thread in running:
            thread.join(max(0.0, deadline - time.monotonic()))
        clean = not any(thread.is_alive() for _, _, thread in running)
        clean = clean and not (self._dispatcher and self._dispatcher.is_alive())
        return clean

    def _recover(self) -> int:
        def recover() -> int:
            now = timezone.now()
            with transaction.atomic():
                running = Job.objects.filter(state=JobState.RUNNING)
                cancelled = running.filter(cancel_requested=True).update(state=JobState.CANCELLED, finished_at=now)
                interrupted = Job.objects.filter(state=JobState.RUNNING).update(
                    state=JobState.FAILED, error_code="interrupted", finished_at=now
                )
                Job.objects.filter(
                    state=JobState.QUEUED, kind__in=[k.name for k in self.kinds.values() if not k.resumable]
                ).update(state=JobState.FAILED, error_code="interrupted", finished_at=now)
                Job.objects.filter(state=JobState.QUEUED).exclude(kind__in=self.kinds).update(
                    state=JobState.FAILED, error_code="unknown_kind", finished_at=now
                )
            return cancelled + interrupted

        count = retry_on_lock(recover)
        self._update_queue_gauge()
        if count:
            log_event(logger, "jobs_recovered", logging.WARNING, count=count)
        return count

    def _remove_leftover_workdirs(self) -> None:
        for entry in self.temp_root.iterdir():
            if _WORKDIR.fullmatch(entry.name) and not entry.is_symlink() and not entry.is_junction():
                shutil.rmtree(entry, ignore_errors=True)

    # Client operations

    def submit(self, kind: str, params: dict[str, Any] | None = None, idempotency_key: str | None = None) -> Job:
        if kind not in self.kinds:
            raise ValueError("unknown job kind")

        def create() -> Job:
            with transaction.atomic():
                if idempotency_key is not None:
                    existing = Job.objects.filter(idempotency_key=idempotency_key).first()
                    if existing is not None:
                        if existing.kind != kind or existing.params != (params or {}):
                            raise IdempotencyConflict
                        return existing
                if Job.objects.filter(state=JobState.QUEUED).count() >= self.max_queued:
                    raise QueueFull
                return Job.objects.create(
                    id=secrets.token_hex(16), kind=kind, params=params or {}, idempotency_key=idempotency_key,
                    created_at=timezone.now(),
                )

        with self._lock:
            job = retry_on_lock(create)
        self._update_queue_gauge()
        self._wake.set()
        return job

    def cancel(self, job_id: str) -> Job | None:
        """A queued job is cancelled at once. For a running job this records the request and signals it."""

        def request() -> int:
            with transaction.atomic():
                done = Job.objects.filter(pk=job_id, state=JobState.QUEUED).update(
                    state=JobState.CANCELLED, cancel_requested=True, finished_at=timezone.now()
                )
                if not done:
                    Job.objects.filter(pk=job_id, state=JobState.RUNNING).update(cancel_requested=True)
            return done

        with self._lock:
            if retry_on_lock(request):
                self._count_outcome(Job.objects.get(pk=job_id).kind, JobState.CANCELLED)
            entry = self._running.get(job_id)
            if entry is not None:
                entry[1].set()
        self._update_queue_gauge()
        return Job.objects.filter(pk=job_id).first()

    def active_count(self) -> int:
        return Job.objects.filter(state__in=ACTIVE_STATES).count()

    # Execution

    def _dispatch_loop(self) -> None:
        try:
            while not self._stopping.is_set():
                try:
                    self._dispatch()
                except Exception:
                    log_event(logger, "dispatch_failed", logging.ERROR, exc_info=True)
                    self._stopping.wait(1.0)
                self._wake.wait(0.5)
                self._wake.clear()
        finally:
            connections["default"].close()

    def _dispatch(self) -> None:
        with self._lock:
            for uses_process, capacity in self._capacity.items():
                free = capacity - sum(1 for entry in self._running.values() if entry[0] == uses_process)
                if free <= 0 or self._stopping.is_set():
                    continue
                names = [name for name, kind in self.kinds.items() if kind.uses_process == uses_process]
                waiting = list(
                    Job.objects.filter(state=JobState.QUEUED, kind__in=names)
                    .order_by("created_at")
                    .values_list("pk", flat=True)[:free]
                )
                for job_id in waiting:
                    if uses_process and not self._admit(job_id):
                        continue
                    self._start_job(job_id, uses_process)
        self._update_queue_gauge()

    def _admit(self, job_id: str) -> bool:
        """A process job starts only if its memory cap (the most it can ever use: the job object enforces it) fits in
        what the computer can spare now, after the caps of the process jobs already running and the reserve for
        Windows and the person's other programs. Otherwise it stays queued; after `defer_seconds` it fails with a
        clear code. Nothing is closed to make room."""
        kind = self.kinds[Job.objects.values_list("kind", flat=True).get(pk=job_id)]
        running = sum(
            self.kinds[running_kind].memory_limit_bytes
            for running_kind in Job.objects.filter(pk__in=list(self._running), state=JobState.RUNNING)
            .values_list("kind", flat=True) if running_kind in self.kinds and self.kinds[running_kind].uses_process
        )
        if resources.ledger.room_for(kind.memory_limit_bytes + running, self._snapshot(), background=True):
            self._deferred.pop(job_id, None)
            resources.ledger.promise(f"job:{job_id}", kind.memory_limit_bytes)
            return True
        if job_id not in self._deferred:
            self._deferred[job_id] = time.monotonic()
            log_event(logger, "job_deferred_memory")
        if time.monotonic() - self._deferred[job_id] >= self._defer_seconds:
            self._deferred.pop(job_id, None)
            retry_on_lock(
                lambda: Job.objects.filter(pk=job_id, state=JobState.QUEUED).update(
                    state=JobState.FAILED, error_code="not_enough_memory", finished_at=timezone.now()
                )
            )
            self._count_outcome(kind.name, JobState.FAILED)
        return False

    def deferred_for_memory(self) -> list[str]:
        """Ids of the jobs waiting for memory (for the status shown to the person)."""
        with self._lock:
            return list(self._deferred)

    def _start_job(self, job_id: str, uses_process: bool) -> None:
        started = timezone.now()
        claimed = retry_on_lock(
            lambda: Job.objects.filter(pk=job_id, state=JobState.QUEUED).update(
                state=JobState.RUNNING, started_at=started
            )
        )
        if not claimed:
            return
        job = Job.objects.get(pk=job_id)
        stop = threading.Event()
        thread = threading.Thread(target=self._run, args=(job, stop, started), name="ioai-job", daemon=True)
        self._running[job_id] = (uses_process, stop, thread)
        metrics.WORKERS_ACTIVE.set(len(self._running))
        thread.start()

    def _run(self, job: Job, stop: threading.Event, started: datetime) -> None:
        kind = self.kinds[job.kind]
        metrics.JOB_QUEUE_WAIT.labels(kind.name).observe(max(0.0, (started - job.created_at).total_seconds()))
        began = time.monotonic()
        deadline = began + kind.timeout_seconds
        last_progress = [0]

        def report(value: int) -> None:
            # Progress only moves forward, which also bounds the number of writes to 100.
            if value > last_progress[0]:
                last_progress[0] = value
                retry_on_lock(lambda: Job.objects.filter(pk=job.pk, state=JobState.RUNNING).update(progress=value))

        state, result, error = JobState.SUCCEEDED, None, ""
        try:
            if kind.handler is not None:
                context = JobContext(job.pk, job.params, stop, lambda: time.monotonic() >= deadline, report)
                context.check()
                result = kind.handler(context)
            else:
                result = run_process_job(kind, job.pk, job.params, self.temp_root, stop, deadline, report)
        except JobStopped:
            state, error = JobState.FAILED, "interrupted" if stop.is_set() else "timeout"
        except JobFailed as failure:
            state, error = JobState.FAILED, failure.code
        except Exception:
            log_event(logger, "job_failed", logging.ERROR, exc_info=True)
            state, error = JobState.FAILED, "job_error"
        try:
            self._finish(job.pk, kind.name, state, result, error)
        except Exception:
            # Left as running; recovery at the next start records it as interrupted.
            log_event(logger, "job_state_not_saved", logging.ERROR, exc_info=True)
        finally:
            metrics.JOB_DURATION.labels(kind.name, str(state)).observe(time.monotonic() - began)
            connections["default"].close()
            with self._lock:
                self._running.pop(job.pk, None)
                resources.ledger.release(f"job:{job.pk}")
                metrics.WORKERS_ACTIVE.set(len(self._running))
            self._wake.set()

    def _finish(
        self, job_id: str, kind: str, state: JobState, result: dict[str, Any] | None, error: str
    ) -> None:
        def write() -> JobState:
            with transaction.atomic():
                job = Job.objects.get(pk=job_id)
                final, code = state, error
                # Work that completed is reported as completed, even if cancellation arrived too late.
                if job.cancel_requested and state != JobState.SUCCEEDED:
                    final, code = JobState.CANCELLED, ""
                changes: dict[str, Any] = {
                    "state": final, "error_code": code, "result": result if final == JobState.SUCCEEDED else None,
                    "finished_at": timezone.now(),
                }
                if final == JobState.SUCCEEDED:
                    changes["progress"] = 100
                Job.objects.filter(pk=job_id, state=JobState.RUNNING).update(**changes)
                self._prune_history()
                return final

        final = retry_on_lock(write)
        self._count_outcome(kind, final)

    def _prune_history(self) -> None:
        finished = Job.objects.exclude(state__in=ACTIVE_STATES)
        keep = finished.order_by("-created_at").values("pk")[:MAX_HISTORY]
        finished.exclude(pk__in=keep).delete()

    def _count_outcome(self, kind: str, state: JobState) -> None:
        metrics.JOBS_TOTAL.labels(kind if kind in self.kinds else metrics.OVERFLOW, str(state)).inc()
        log_event(logger, f"job_{state}")

    def _update_queue_gauge(self) -> None:
        metrics.JOBS_QUEUED.set(Job.objects.filter(state=JobState.QUEUED).count())
