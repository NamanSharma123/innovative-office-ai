"""Application side of OCR: the gate, the job kind, and the recognised text kept in memory until it is saved."""

import base64
import contextlib
import json
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.private_dirs import ensure_private_directory
from engine import ocr
from jobs.manager import JobManager
from jobs.models import Job
from jobs.process_runner import remove_workdir, run_process_job
from jobs.registry import JobContext, JobFailed, JobKind, JobStopped

OCR_KIND = "ocr_task"
TIMEOUT_SECONDS = 600
QUICK_TIMEOUT_SECONDS = 30
KEPT_RESULTS = 5
# The same reason as engine.pdf_service.PDF_USER_FILES_ENABLED: untrusted input to native parsers that run under the
# user's rights. A code constant: no setting, option, variable or request can enable it.
OCR_USER_FILES_ENABLED = False

_WORKER = JobKind(
    name="ocr_worker", timeout_seconds=TIMEOUT_SECONDS, target="engine.ocr:recognize",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=4,
)
_PREVIEW = JobKind(
    name="ocr_preview", timeout_seconds=QUICK_TIMEOUT_SECONDS, target="engine.ocr:picture_preview",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=2,
)


class OcrService:
    # True only in a developer subclass that takes nothing but its own generated fixtures; the screen says so.
    test_only = False

    def __init__(self, temp_root: Path, language_dir: Path) -> None:
        self.temp_root = temp_root
        self.language_dir = language_dir
        self.enabled = OCR_USER_FILES_ENABLED
        # Recognised text is document content: kept in memory only, never in the database or a log.
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._results_lock = threading.Lock()
        self._quick_lock = threading.Lock()

    def languages(self) -> list[str]:
        return ocr.available_choices(ocr.find_tesseract(), self.language_dir)

    def _worker(
        self, kind: JobKind, job_id: str, params: dict[str, Any], stop: threading.Event, timeout: float,
        report: Callable[[int], None],
    ) -> dict[str, Any]:
        return run_process_job(kind, job_id, params, self.temp_root, stop, time.monotonic() + timeout, report)

    def _staging(self, job_id: str) -> Path:
        return ensure_private_directory(self.temp_root / f"ocr-{job_id}")

    def look(self, source: Path, page: int) -> dict[str, Any]:
        if not self.enabled:
            raise JobFailed("ocr_disabled")
        if not self._quick_lock.acquire(timeout=QUICK_TIMEOUT_SECONDS):
            raise JobFailed("timeout")
        job_id = uuid.uuid4().hex
        staging = None
        try:
            staging = self._staging(job_id)
            params = {"image": str(source), "page": page, "staging": str(staging)}
            try:
                stop = threading.Event()
                result = self._worker(_PREVIEW, job_id, params, stop, QUICK_TIMEOUT_SECONDS, lambda _: None)
            except JobStopped:
                raise JobFailed("timeout") from None
            result["png"] = base64.b64encode((staging / "page.png").read_bytes()).decode("ascii")
            return result
        finally:
            if staging is not None:
                remove_workdir(staging)
            self._quick_lock.release()

    def job_kind(self) -> JobKind:
        def handler(context: JobContext) -> dict[str, Any]:
            if not self.enabled:
                raise JobFailed("ocr_disabled")
            staging = self._staging(context.job_id)
            try:
                params = {**context.params, "staging": str(staging), "language_dir": str(self.language_dir)}
                summary = self._worker(_WORKER, context.job_id, params, context.stop, TIMEOUT_SECONDS, context.progress)
                context.check()
                result = json.loads((staging / "result.json").read_text(encoding="utf-8"))
            except OSError as error:
                raise JobFailed("ocr_failed") from error
            finally:
                with contextlib.suppress(OSError):
                    remove_workdir(staging)
            with self._results_lock:
                self._results[context.job_id] = result
                while len(self._results) > KEPT_RESULTS:
                    self._results.popitem(last=False)
            return summary

        return JobKind(name=OCR_KIND, timeout_seconds=TIMEOUT_SECONDS, handler=handler, resumable=False)

    def result(self, job_id: str) -> dict[str, Any] | None:
        with self._results_lock:
            return self._results.get(job_id)

    def submit(self, manager: JobManager, source: Path, language: str, columns: bool) -> Job:
        return manager.submit(OCR_KIND, {"image": str(source), "language": language, "columns": columns})
