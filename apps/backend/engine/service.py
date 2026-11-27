"""Application operations on documents: create, open and the document job kind."""

import logging
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from engine.adapter import EXTENSIONS, create_blank_document, launch_editor
from engine.detect import Engine
from jobs import recent
from jobs.models import RecentFile
from jobs.process_runner import remove_workdir
from jobs.registry import JobContext, JobFailed, JobKind

logger = logging.getLogger("ioai.documents")

CREATE_KIND = "document_create"
CREATE_TIMEOUT_SECONDS = 180

EditorLauncher = Callable[[Engine, Path, Path], None]


class EngineService:
    def __init__(
        self, engine: Engine, editor_profile: Path, temp_root: Path, launcher: EditorLauncher = launch_editor
    ) -> None:
        self.engine = engine
        self.editor_profile = editor_profile
        self.temp_root = temp_root
        self._launcher = launcher

    def open_in_editor(self, document: Path) -> None:
        """The document is validated again immediately before the editor is started on it.

        A race remains between this check and LibreOffice opening the file.
        """
        path = validate_document_path(str(document))
        self._launcher(self.engine, self.editor_profile, path)
        recent.record_opened(path)

    def open_recent(self, recent_id: int) -> str:
        entry = RecentFile.objects.filter(pk=recent_id).first()
        if entry is None:
            raise AccessError("unknown_document")
        self.open_in_editor(Path(entry.path))
        return str(entry.name)

    def create_kind(self) -> JobKind:
        # A queued request must not create files or open windows after a restart the user did not expect.
        return JobKind(CREATE_KIND, timeout_seconds=CREATE_TIMEOUT_SECONDS, handler=self._create, resumable=False)

    def _create(self, context: JobContext) -> dict[str, Any]:
        document_type = context.params["type"]
        workdir = ensure_private_directory(self.temp_root / f"job-{context.job_id}")
        started = time.monotonic()
        try:
            output, timings = create_blank_document(
                self.engine, document_type, workdir, context.job_id, context.stop,
                started + CREATE_TIMEOUT_SECONDS, context.progress,
            )
            context.check()
            try:
                # The destination is checked again: it may have changed since the save dialog.
                target = validate_output_path(context.params["target"], EXTENSIONS[document_type])
                with atomic_output(target) as partial:
                    shutil.copyfile(output, partial)
            except FileExistsError as error:
                raise JobFailed("target_exists") from error
            except AccessError as error:
                raise JobFailed(error.code if error.code == "target_exists" else "save_location_refused") from error
            except OSError as error:
                raise JobFailed("save_failed") from error
        finally:
            remove_workdir(workdir)
        total_ms = round((time.monotonic() - started) * 1000)
        result: dict[str, Any] = {"name": target.name, **timings, "total_ms": total_ms}
        # The file now exists. A problem opening the editor must not report the creation as failed.
        try:
            self.open_in_editor(target)
            result["editor_started"] = True
        except (JobFailed, AccessError):
            log_event(logger, "editor_not_started", logging.ERROR)
            result["editor_started"] = False
        return result
