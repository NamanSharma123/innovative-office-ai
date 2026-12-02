"""Application operations on documents: create, open and the document job kind."""

import hashlib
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
from engine.adapter import EXTENSIONS, create_blank_document
from engine.detect import Engine
from engine.editor import launch_editor
from engine.netguard import NetworkGuard, NetworkProtection
from engine.validator import DocumentRejected, Result, prepare_for_opening
from jobs import recent
from jobs.models import RecentFile
from jobs.process_runner import remove_workdir
from jobs.registry import JobContext, JobFailed, JobKind

logger = logging.getLogger("ioai.documents")

CREATE_KIND = "document_create"
CREATE_TIMEOUT_SECONDS = 180
# Only these integers are accepted from the engine worker's reply (review J10).
_TIMING_KEYS = ("engine_start_ms", "create_ms", "reopen_ms")

EditorLauncher = Callable[..., None]
# The input filter forced for each validated extension (ADR 0003, review H3).
INPUT_FILTERS = {
    ".docx": "MS Word 2007 XML", ".xlsx": "Calc MS Excel 2007 XML", ".pptx": "Impress MS PowerPoint 2007 XML",
    ".odt": "writer8", ".ods": "calc8", ".odp": "impress8",
}


class DocumentRejectedError(AccessError):
    """The structural validator refused the document. `reasons` are fixed plain-language sentences."""

    def __init__(self, result: Result) -> None:
        super().__init__("document_rejected")
        self.reasons = result.reasons()
        self.finding_codes = sorted({finding.code for finding in result.findings})

# Opening files the application did not just create stays off until the P1-10 security gate passes
# (threat model SR-08, SR-10). A code constant: no setting, option, variable or request can enable it.
# A file the user selects is not thereby safe.
OPENING_USER_FILES_ENABLED = False


def file_digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class EngineService:
    def __init__(
        self, engine: Engine, editor_profiles: Path, temp_root: Path, launcher: EditorLauncher = launch_editor,
        network_guard: NetworkGuard | None = None,
    ) -> None:
        self.engine = engine
        self.network_guard = network_guard or NetworkGuard(engine.program)
        self.editor_profiles = editor_profiles
        self.temp_root = temp_root
        self._launcher = launcher
        # Only tests, with documents they generate themselves, set this on an instance.
        self.opening_enabled = OPENING_USER_FILES_ENABLED

    def network_protection(self) -> NetworkProtection:
        return self.network_guard.status()

    def open_in_editor(self, document: Path) -> None:
        """Opens a file chosen by the user. Refused unless opening is enabled AND network protection is verified."""
        if not self.opening_enabled:
            raise AccessError("opening_disabled")
        # Fail safe: LibreOffice's own settings do not stop every request (linked video). Without the verified
        # program-specific firewall rules, a user's document is not opened at all.
        if not self.network_protection().protected:
            raise AccessError("network_protection_missing")
        path = validate_document_path(str(document))
        # One layer of several (ADR 0003): a structural check of a private copy. Not a sandbox or network control.
        try:
            prepared = prepare_for_opening(path, self.temp_root)
        except DocumentRejected as rejected:
            raise DocumentRejectedError(rejected.result) from None
        try:
            # The editor opens the original only if it still has the bytes that were checked.
            self._launch(path, expected_sha256=prepared.sha256, input_filter=INPUT_FILTERS[path.suffix.lower()])
        finally:
            shutil.rmtree(prepared.copy.parent, ignore_errors=True)

    def _launch(
        self, document: Path, expected_sha256: str | None = None, input_filter: str | None = None
    ) -> None:
        """The document is validated again immediately before the editor is started on it.

        With `expected_sha256`, the file must still be the bytes this application wrote (review J4).
        A race remains between these checks and LibreOffice opening the file.
        """
        path = validate_document_path(str(document))
        if expected_sha256 is not None and file_digest(path) != expected_sha256:
            raise AccessError("file_changed")
        if input_filter is None:
            self._launcher(self.engine, self.editor_profiles, path)
        else:
            self._launcher(self.engine, self.editor_profiles, path, input_filter)
        recent.record_opened(path)

    def open_recent(self, recent_id: int) -> str:
        if not self.opening_enabled:
            raise AccessError("opening_disabled")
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
                written = file_digest(output)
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
        accepted = {key: timings[key] for key in _TIMING_KEYS if type(timings.get(key)) is int}
        result: dict[str, Any] = {"name": target.name, **accepted, "total_ms": total_ms}
        # The file now exists. A problem opening the editor must not report the creation as failed.
        try:
            # The one file that may be opened while opening is disabled: the blank document made just now.
            self._launch(target, expected_sha256=written)
            result["editor_started"] = True
        except (JobFailed, AccessError):
            log_event(logger, "editor_not_started", logging.ERROR)
            result["editor_started"] = False
        return result
