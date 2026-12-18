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


class TranslateService:
    def __init__(self, temp_root: Path, models: Path) -> None:
        self.temp_root = temp_root
        self.models = models
        self._boundary = ParserBoundary(temp_root) if sys.platform == "darwin" else None
        # The user's words and the translation are document content: never in the database or a log.
        self._pending: OrderedDict[str, str] = OrderedDict()
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def directions(self) -> list[str]:
        return [name for name in translate.MODELS if translate.verified(self.models, name)]

    def submit(self, manager: JobManager, direction: str, text: str) -> Job:
        """Raises QueueFull. The job record holds only a random reference to the text."""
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
                params = {"models": str(self.models), "direction": context.params["direction"], "text": text,
                          "staging": str(staging)}
                deadline = time.monotonic() + TIMEOUT_SECONDS
                if self._boundary is None:
                    summary = run_process_job(_WORKER, context.job_id, params, self.temp_root, context.stop,
                                              deadline, context.progress)
                else:
                    direction = str(params["direction"])
                    if not translate.verified(self.models, direction) or not self._boundary.verified(no_children=True):
                        raise JobFailed("translation_unavailable")
                    files = [self.models / direction / name for name in translate.MODELS[direction]]
                    summary = self._boundary.run(
                        _WORKER, context.job_id, params, context.stop, deadline, context.progress,
                        inputs={}, outputs=("result.json",), no_children=True,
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
    if not isinstance(text, str) or len(text) > translate.MAX_OUTPUT or type(differ) is not bool:
        raise JobFailed("translation_failed")
    return {"text": text, "numbers_differ": differ}
