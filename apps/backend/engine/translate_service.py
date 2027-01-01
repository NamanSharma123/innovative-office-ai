"""Application side of translation: which directions exist, the job, and text held in memory only."""

import contextlib
import json
import secrets
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from core.private_dirs import ensure_private_directory
from engine import translate
from engine.text_documents import FORMAT
from jobs.manager import MAX_QUEUED, JobManager
from jobs.models import Job
from jobs.parser_boundary import ParserBoundary
from jobs.process_runner import remove_workdir, run_process_job
from jobs.registry import JobContext, JobFailed, JobKind

TRANSLATE_KIND = "translate_task"
TIMEOUT_SECONDS = 300
KEPT = 5

_WORKER = JobKind(
    name="translate_worker", timeout_seconds=TIMEOUT_SECONDS, target="engine.translate:translate",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=3,
)
_DOCUMENT = JobKind(
    name="translate_document", timeout_seconds=TIMEOUT_SECONDS, target="engine.translate:translate_document",
    memory_limit_bytes=1024 * 1024 * 1024, process_limit=3,
)


class TranslateService:
    def __init__(self, temp_root: Path, models: Path) -> None:
        self.temp_root = temp_root
        self.models = models
        self._boundary = ParserBoundary(temp_root)
        # The user's words and the translation are document content: never in the database or a log.
        self._pending: OrderedDict[str, str | Path] = OrderedDict()
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def directions(self) -> list[str]:
        return [name for name in translate.MODELS if translate.verified(self.models, name)]

    @property
    def documents(self) -> bool:
        """A picked file is untrusted, so it is read only where the worker boundary can be verified."""
        # The Mac is asked when the job starts. Elsewhere a computer may lack the boundary, so nothing is offered there.
        return sys.platform == "darwin" or (bool(self.directions()) and self._boundary.verified(no_children=True))

    def submit(self, manager: JobManager, direction: str, text: str | Path) -> Job:
        """Raises QueueFull. The job record holds only a random reference to the text or the picked file."""
        reference = secrets.token_hex(16)
        with self._lock:
            self._pending[reference] = text
            # A job cancelled while queued never takes its text.
            while len(self._pending) > MAX_QUEUED * 2:
                self._pending.popitem(last=False)
        try:
            return manager.submit(TRANSLATE_KIND, {"direction": direction, "content": reference})
        except Exception:
            with self._lock:
                self._pending.pop(reference, None)
            raise

    def job_kind(self) -> JobKind:
        def handler(context: JobContext) -> dict[str, Any]:
            with self._lock:
                text = self._pending.pop(context.params["content"], None)
            if text is None:
                raise JobFailed("content_unavailable")
            staging = ensure_private_directory(self.temp_root / f"translate-{context.job_id}")
            try:
                params = {"models": str(self.models), "direction": context.params["direction"],
                          "staging": str(staging), ("source" if isinstance(text, Path) else "text"): str(text)}
                deadline = time.monotonic() + TIMEOUT_SECONDS
                if sys.platform == "win32" and not isinstance(text, Path):
                    # Typed text and pinned files only (ADR 0007): a limited process, not the container.
                    summary = run_process_job(_WORKER, context.job_id, params, self.temp_root, context.stop,
                                              deadline, context.progress)
                else:
                    direction = str(params["direction"])
                    if not translate.verified(self.models, direction) or not self._boundary.verified(no_children=True):
                        raise JobFailed("translation_unavailable")
                    files = [self.models / direction / name for name in translate.MODELS[direction]]
                    picked = isinstance(text, Path)
                    summary = self._boundary.run(
                        _DOCUMENT if picked else _WORKER, context.job_id, params, context.stop, deadline,
                        context.progress, inputs={"source": translate.MAX_DOCUMENT_BYTES} if picked else {},
                        outputs=("result.json",), no_children=True,
                        folders={"models": (files, 256 * 1024 * 1024)},
                    )
                context.check()
                result = _checked((staging / "result.json").read_bytes())
            except OSError as error:
                raise JobFailed("translation_failed") from error
            finally:
                with contextlib.suppress(OSError):
                    remove_workdir(staging)
            with self._lock:
                self._results[context.job_id] = result
                while len(self._results) > KEPT:
                    self._results.popitem(last=False)
            return summary

        return JobKind(name=TRANSLATE_KIND, timeout_seconds=TIMEOUT_SECONDS, handler=handler, resumable=False)

    def result(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._results.get(job_id)


def _checked(data: bytes) -> dict[str, Any]:
    try:
        found = json.loads(data)
        text, differ = found["text"], found["numbers_differ"]
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise JobFailed("translation_failed") from error
    limit = 4 * translate.MAX_DOCUMENT_TEXT
    if not isinstance(text, str) or len(text) > limit or type(differ) is not bool:
        raise JobFailed("translation_failed")
    result = {"text": text, "numbers_differ": differ}
    if "formats" in found:
        source, formats = found.get("source"), found["formats"]
        if (not isinstance(source, str) or len(source) > translate.MAX_DOCUMENT_TEXT or not isinstance(formats, list)
                or len(formats) != text.count("\n") + 1
                or not all(isinstance(item, str) and FORMAT.fullmatch(item) for item in formats)):
            raise JobFailed("translation_failed")
        result |= {"source": source, "formats": formats}
    return result
