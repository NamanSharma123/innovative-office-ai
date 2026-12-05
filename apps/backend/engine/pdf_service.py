"""Application side of the PDF tools: the gate, the job kind, staging and publishing."""

import base64
import contextlib
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.atomic import atomic_output
from core.private_dirs import ensure_private_directory
from engine.pdf import OUTPUT_SUFFIXES
from jobs.manager import JobManager
from jobs.models import Job
from jobs.process_runner import remove_workdir, run_process_job
from jobs.registry import JobContext, JobFailed, JobKind, JobStopped

PDF_KIND = "pdf_task"
TIMEOUT_SECONDS = 180
QUICK_TIMEOUT_SECONDS = 30
# PDF and image files chosen by the user are untrusted input to native parsers running under the user's own rights.
# They stay refused until the isolation gate that also holds back opening documents is met (threat model SR-08,
# SR-10). A code constant: no setting, option, variable or request can enable it.
PDF_USER_FILES_ENABLED = False

_WORKER = JobKind(
    name="pdf_worker", timeout_seconds=TIMEOUT_SECONDS, target="engine.pdf:run",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=2,
)


class PdfService:
    # True only in a developer subclass that takes nothing but its own generated fixtures; the screen says so.
    test_only = False

    def __init__(self, temp_root: Path) -> None:
        self.temp_root = temp_root
        # Only tests, with files they generate themselves, set this on an instance.
        self.enabled = PDF_USER_FILES_ENABLED
        self._quick_lock = threading.Lock()

    def _worker(
        self, job_id: str, params: dict[str, Any], stop: threading.Event, timeout: float,
        report: Callable[[int], None],
    ) -> dict[str, Any]:
        return run_process_job(_WORKER, job_id, params, self.temp_root, stop, time.monotonic() + timeout, report)

    def _staging(self, job_id: str) -> Path:
        return ensure_private_directory(self.temp_root / f"pdf-{job_id}")

    def look(self, source: Path, page: int | None = None) -> dict[str, Any]:
        """Page count and properties, or one page as a PNG. One at a time, so previews cannot pile up workers."""
        if not self.enabled:
            raise JobFailed("pdf_disabled")
        if not self._quick_lock.acquire(timeout=QUICK_TIMEOUT_SECONDS):
            raise JobFailed("timeout")
        job_id = uuid.uuid4().hex
        staging = None
        try:
            staging = self._staging(job_id)
            params = {
                "operation": "info" if page is None else "preview", "inputs": [str(source)],
                "staging": str(staging), "options": {} if page is None else {"page": page},
            }
            try:
                result = self._worker(job_id, params, threading.Event(), QUICK_TIMEOUT_SECONDS, lambda _: None)
            except JobStopped:
                raise JobFailed("timeout") from None
            if page is not None:
                result["png"] = base64.b64encode((staging / "page.png").read_bytes()).decode("ascii")
            return result
        finally:
            if staging is not None:
                remove_workdir(staging)
            self._quick_lock.release()

    def job_kind(self) -> JobKind:
        def handler(context: JobContext) -> dict[str, Any]:
            # Checked again when the job runs: a queued job does not carry permission with it.
            if not self.enabled:
                raise JobFailed("pdf_disabled")
            operation = str(context.params["operation"])
            target = Path(str(context.params["target"]))
            staging = self._staging(context.job_id)
            try:
                result = self._worker(
                    context.job_id, {**context.params, "staging": str(staging)}, context.stop, TIMEOUT_SECONDS,
                    context.progress,
                )
                context.check()
                with atomic_output(target) as temporary:
                    shutil.copyfile(staging / f"result{OUTPUT_SUFFIXES[operation]}", temporary)
            except FileExistsError as error:
                raise JobFailed("target_exists") from error
            except OSError as error:
                raise JobFailed("save_failed") from error
            finally:
                with contextlib.suppress(OSError):
                    remove_workdir(staging)
            return result

        return JobKind(name=PDF_KIND, timeout_seconds=TIMEOUT_SECONDS, handler=handler, resumable=False)

    def submit(
        self, manager: JobManager, operation: str, inputs: list[Path], target: Path, options: dict[str, Any],
    ) -> Job:
        params = {
            "operation": operation, "inputs": [str(path) for path in inputs], "target": str(target),
            "options": options,
        }
        return manager.submit(PDF_KIND, params)
