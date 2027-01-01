"""Application side of the PDF tools: the gate, the job kind, staging and publishing."""

import base64
import contextlib
import secrets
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
from engine import pdf_stamp
from engine.pdf import MAX_TOTAL_BYTES, OUTPUT_SUFFIXES, PRINT_SIDE, output_suffix
from jobs.manager import MAX_QUEUED, JobManager
from jobs.models import Job
from jobs.parser_boundary import ParserBoundary, checked_result
from jobs.process_runner import remove_workdir, run_process_job
from jobs.registry import JobContext, JobFailed, JobKind, JobStopped

PDF_KIND = "pdf_task"
TIMEOUT_SECONDS = 180
_STAMP_BYTES = 32 * 1024 * 1024
QUICK_TIMEOUT_SECONDS = 30
# PDF files chosen by the user are untrusted input to native parsers. They are accepted ONLY when the parser container
# (ADR 0006) has been verified on this computer in this run; otherwise they are refused (threat model SR-08, SR-10).
# A code constant: no setting, option, variable or request can bypass the verification.
PDF_USER_FILES_ENABLED = True
_OUTPUT_NAMES = (
    "page.png", "page.raw", "print.pdf", *sorted({f"result{suffix}" for suffix in OUTPUT_SUFFIXES.values()}),
)

_WORKER = JobKind(
    name="pdf_worker", timeout_seconds=TIMEOUT_SECONDS, target="engine.pdf:run",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=2,
)


class PdfService:
    # True only in a developer subclass that takes nothing but its own generated fixtures; the screen says so.
    test_only = False

    def __init__(self, temp_root: Path, boundary: ParserBoundary | None = None) -> None:
        self.temp_root = temp_root
        self.boundary = boundary or ParserBoundary(temp_root)
        # Only tests, with files they generate themselves, set `enabled` on an instance.
        self._forced: bool | None = None
        self._quick_lock = threading.Lock()
        self._saved: dict[str, Path] = {}   # job id -> the file a finished job saved (newest 50), to view it in place
        # Passwords and typed words wait here under a random name. The database and the logs never hold them.
        self._private: OrderedDict[str, dict[str, str]] = OrderedDict()
        self._private_lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        if self._forced is not None:
            return self._forced
        return PDF_USER_FILES_ENABLED and self.boundary.verified(no_children=True)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._forced = value

    def _worker(
        self, job_id: str, params: dict[str, Any], stop: threading.Event, timeout: float,
        report: Callable[[int], None],
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        if self.boundary.verified(no_children=True):
            return checked_result(self.boundary.run(
                _WORKER, job_id, params, stop, deadline, report,
                inputs={"inputs": MAX_TOTAL_BYTES, **({"stamp": _STAMP_BYTES} if "stamp" in params else {})},
                outputs=_OUTPUT_NAMES, no_children=True,
            ))
        if self._forced:  # tests and developer fixtures only; the product never sets it
            return run_process_job(_WORKER, job_id, params, self.temp_root, stop, deadline, report)
        raise JobFailed("pdf_disabled")

    def _staging(self, job_id: str) -> Path:
        return ensure_private_directory(self.temp_root / f"pdf-{job_id}")

    def look(
        self, source: Path, page: int | None = None, side: int | None = None, query: str | None = None,
    ) -> dict[str, Any]:
        """Page count and properties, one page as a PNG (any size from a thumbnail to a zoomed page), or the pages
        that hold some words. One at a time, so previews cannot pile up workers."""
        if not self.enabled:
            raise JobFailed("pdf_disabled")
        if not self._quick_lock.acquire(timeout=QUICK_TIMEOUT_SECONDS):
            raise JobFailed("timeout")
        job_id = uuid.uuid4().hex
        staging = None
        try:
            staging = self._staging(job_id)
            operation: str = "info"
            options: dict[str, Any] = {}
            if query is not None:
                operation, options = "search", {"query": query}
            elif page is not None:
                operation, options = "preview", {"page": page, **({} if side is None else {"side": side})}
            params: dict[str, Any] = {
                "operation": operation, "inputs": [str(source)], "staging": str(staging), "options": options,
            }
            try:
                result = self._worker(job_id, params, threading.Event(), QUICK_TIMEOUT_SECONDS, lambda _: None)
            except JobStopped:
                raise JobFailed("timeout") from None
            if operation == "preview":
                result["png"] = base64.b64encode((staging / "page.png").read_bytes()).decode("ascii")
            return result
        finally:
            if staging is not None:
                remove_workdir(staging)
            self._quick_lock.release()

    def printable(self, source: Path) -> bytes:
        """The pages as pictures in a PDF made by the worker, for the system's print window."""
        return self._quick("print", source, {}, "print.pdf", TIMEOUT_SECONDS)[1]

    def pixels(self, source: Path, page: int) -> dict[str, Any]:
        """One page for the Windows printer. The worker is not trusted, so its figures must fit its bytes."""
        result, payload = self._quick("pixels", source, {"page": page}, "page.raw", QUICK_TIMEOUT_SECONDS)
        width, height = result.get("width"), result.get("height")
        if not (type(width) is int and type(height) is int and 0 < width <= 2 * PRINT_SIDE
                and 0 < height <= 2 * PRINT_SIDE):
            raise JobFailed("damaged_pdf")
        stride = (width * 3 + 3) // 4 * 4
        if len(payload) != stride * height:
            raise JobFailed("damaged_pdf")
        return {"width": width, "height": height, "stride": stride, "pixels": payload}

    def _quick(self, operation: str, source: Path, options: dict[str, Any], name: str,
               seconds: float) -> tuple[dict[str, Any], bytes]:
        if not self.enabled:
            raise JobFailed("pdf_disabled")
        if not self._quick_lock.acquire(timeout=QUICK_TIMEOUT_SECONDS):
            raise JobFailed("timeout")
        job_id = uuid.uuid4().hex
        staging = None
        try:
            staging = self._staging(job_id)
            params: dict[str, Any] = {
                "operation": operation, "inputs": [str(source)], "staging": str(staging), "options": options,
            }
            try:
                result = self._worker(job_id, params, threading.Event(), seconds, lambda _: None)
            except JobStopped:
                raise JobFailed("timeout") from None
            return result, (staging / name).read_bytes()
        finally:
            if staging is not None:
                remove_workdir(staging)
            self._quick_lock.release()

    def saved_file(self, job_id: str) -> Path | None:
        return self._saved.get(job_id)

    def job_kind(self) -> JobKind:
        def handler(context: JobContext) -> dict[str, Any]:
            # Checked again when the job runs: a queued job does not carry permission with it.
            if not self.enabled:
                raise JobFailed("pdf_disabled")
            operation = str(context.params["operation"])
            target = Path(str(context.params["target"]))
            params = dict(context.params)
            private: dict[str, str] = {}
            if (reference := params.pop("private", None)) is not None:
                with self._private_lock:
                    kept = self._private.pop(reference, None)
                if kept is None:
                    raise JobFailed("content_unavailable")
                private = kept
            staging = self._staging(context.job_id)
            try:
                if "text" in private:
                    params["options"] = {**params.get("options", {}), "text": private["text"]}
                    stamp = staging / "stamp.png"
                    if operation == "watermark" and pdf_stamp.draw(private["text"], stamp):
                        params["stamp"] = str(stamp)
                if "password" in private:
                    params["password"] = private["password"]
                result = self._worker(
                    context.job_id, {**params, "staging": str(staging)}, context.stop, TIMEOUT_SECONDS,
                    context.progress,
                )
                context.check()
                with atomic_output(target) as temporary:
                    shutil.copyfile(staging / f"result{output_suffix(operation, len(params['inputs']))}", temporary)
                self._saved[context.job_id] = target
                while len(self._saved) > 50:
                    self._saved.pop(next(iter(self._saved)))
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
        private: dict[str, str] | None = None,
    ) -> Job:
        params = {
            "operation": operation, "inputs": [str(path) for path in inputs], "target": str(target),
            "options": options,
        }
        if not private:
            return manager.submit(PDF_KIND, params)
        reference = secrets.token_hex(16)
        with self._private_lock:
            self._private[reference] = dict(private)
            # A job cancelled while queued never takes its words.
            while len(self._private) > MAX_QUEUED * 2:
                self._private.popitem(last=False)
        try:
            return manager.submit(PDF_KIND, {**params, "private": reference})
        except Exception:
            with self._private_lock:
                self._private.pop(reference, None)
            raise
