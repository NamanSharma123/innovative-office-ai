"""Application side of OCR: the gate, the job kind, and the recognised text kept in memory until it is saved."""

import base64
import contextlib
import json
import shutil
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.atomic import atomic_output
from core.private_dirs import ensure_private_directory
from engine import ocr
from jobs.manager import JobManager
from jobs.models import Job
from jobs.parser_boundary import ParserBoundary, checked_result
from jobs.process_runner import remove_workdir, run_process_job
from jobs.registry import JobContext, JobFailed, JobKind, JobStopped

OCR_KIND = "ocr_task"
TIMEOUT_SECONDS = 600
QUICK_TIMEOUT_SECONDS = 30
KEPT_RESULTS = 5
# As engine.pdf_service.PDF_USER_FILES_ENABLED: pictures and scans are accepted only when the parser container has been
# verified on this computer. Recognition needs one child process (Tesseract), which stays inside the same container.
OCR_USER_FILES_ENABLED = True
_OUTPUT_NAMES = ("page.png", "result.json", "searchable.pdf")
_LANGUAGE_BYTES = 64 * 1024 * 1024

_WORKER = JobKind(
    name="ocr_worker", timeout_seconds=TIMEOUT_SECONDS, target="engine.ocr:recognize",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=4,
)
_PREVIEW = JobKind(
    name="ocr_preview", timeout_seconds=QUICK_TIMEOUT_SECONDS, target="engine.ocr:picture_preview",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=2,
)


def _checked_text(data: bytes) -> dict[str, Any]:
    """The worker's text file is untrusted: its size, names and kinds are checked before it is kept."""
    try:
        found = json.loads(data)
        text, truncated, pages = found["text"], found["truncated"], found["pages"]
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise JobFailed("ocr_failed") from error
    if not isinstance(text, str) or len(text) > ocr.MAX_TEXT or type(truncated) is not bool or type(pages) is not int:
        raise JobFailed("ocr_failed")
    sure, doubtful = found.get("confidence"), found.get("doubtful", [])
    if sure is not None and not (type(sure) is int and 0 <= sure <= 100):
        raise JobFailed("ocr_failed")
    if not (isinstance(doubtful, list) and len(doubtful) <= ocr.MAX_DOUBTFUL
            and all(isinstance(word, str) and len(word) <= 60 for word in doubtful)):
        raise JobFailed("ocr_failed")
    return {"text": text, "truncated": truncated, "pages": pages, "confidence": sure, "doubtful": doubtful}


class OcrService:
    # True only in a developer subclass that takes nothing but its own generated fixtures; the screen says so.
    test_only = False

    def __init__(self, temp_root: Path, language_dir: Path, boundary: ParserBoundary | None = None) -> None:
        self.temp_root = temp_root
        self.language_dir = language_dir
        self.boundary = boundary or ParserBoundary(temp_root)
        # Only tests, with files they generate themselves, set `enabled` on an instance.
        self._forced: bool | None = None
        # Recognised text is document content: kept in memory only, never in the database or a log.
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._results_lock = threading.Lock()
        self._quick_lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        if self._forced is not None:
            return self._forced
        return OCR_USER_FILES_ENABLED and self.boundary.verified(no_children=False)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._forced = value

    def languages(self) -> list[str]:
        return ocr.available_choices(ocr.find_tesseract(), self.language_dir)

    def _worker(
        self, kind: JobKind, job_id: str, params: dict[str, Any], stop: threading.Event, timeout: float,
        report: Callable[[int], None],
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        if not self.boundary.verified(no_children=False):
            if self._forced:  # tests and developer fixtures only; the product never sets it
                return run_process_job(kind, job_id, params, self.temp_root, stop, deadline, report)
            raise JobFailed("ocr_disabled")
        sent = dict(params)
        folders = None
        if "language_dir" in params:
            # The container cannot read the application's folders: the parent hands over the checked Tesseract folder
            # and copies of the language files (each still checked against its pinned hash inside the worker).
            program = ocr.find_tesseract()
            if program is None:
                raise JobFailed("ocr_unavailable")
            sent["program"] = str(program)
            files = [
                path for name in ocr.APP_LANGUAGE_DATA
                if (path := self.language_dir / f"{name}.traineddata").is_file()
            ]
            folders = {"language_dir": (files, _LANGUAGE_BYTES)}
        return checked_result(self.boundary.run(
            kind, job_id, sent, stop, deadline, report, inputs={"image": ocr.MAX_PDF_BYTES},
            outputs=_OUTPUT_NAMES, no_children=False, folders=folders,
        ))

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
                target = context.params.get("target")
                params = {**context.params, "staging": str(staging), "language_dir": str(self.language_dir)}
                summary = self._worker(_WORKER, context.job_id, params, context.stop, TIMEOUT_SECONDS, context.progress)
                context.check()
                result = _checked_text((staging / "result.json").read_bytes())
                if target is not None:
                    try:
                        with atomic_output(Path(str(target))) as temporary:
                            shutil.copyfile(staging / "searchable.pdf", temporary)
                    except FileExistsError as error:
                        raise JobFailed("target_exists") from error
                    except OSError as error:
                        raise JobFailed("save_failed") from error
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

    def submit(
        self, manager: JobManager, source: Path, language: str, columns: bool, pages: str = "",
        region: dict[str, float] | None = None, target: Path | None = None,
    ) -> Job:
        """With `target` the pages are also saved there as a PDF whose text can be found and copied."""
        params: dict[str, Any] = {"image": str(source), "language": language, "columns": columns}
        if pages.strip():
            params["pages"] = pages.strip()
        if region:
            params["region"] = region
        if target is not None:
            params.update(searchable=True, target=str(target))
        return manager.submit(OCR_KIND, params)
