"""Application operations on documents: create, open and the document job kind."""

import contextlib
import hashlib
import logging
import secrets
import shutil
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from engine.adapter import EXTENSIONS, create_blank_document, export_pdf
from engine.detect import Engine
from engine.editor import launch_editor, launch_restricted_editor
from engine.netguard import NetworkGuard, NetworkProtection
from engine.validator import Result
from engine.workcopy import SessionError, SessionRejected, Summary, WorkCopies
from jobs import recent
from jobs.manager import JobManager
from jobs.models import ACTIVE_STATES, Job, RecentFile
from jobs.process_runner import remove_workdir
from jobs.registry import JobContext, JobFailed, JobKind

logger = logging.getLogger("ioai.documents")

CREATE_KIND = "document_create"
CREATE_TIMEOUT_SECONDS = 180
GENERATE_KIND = "document_generate"
# Only these integers are accepted from the engine worker's reply (review J10).
_TIMING_KEYS = ("engine_start_ms", "create_ms", "reopen_ms")

EditorLauncher = Callable[..., None]
# The input filter forced for each validated extension (ADR 0003, review H3).
INPUT_FILTERS = {
    ".docx": "MS Word 2007 XML", ".xlsx": "Calc MS Excel 2007 XML", ".pptx": "Impress MS PowerPoint 2007 XML",
    ".odt": "writer8", ".ods": "calc8", ".odp": "impress8",
    ".docm": "MS Word 2007 XML VBA", ".xlsm": "Calc MS Excel 2007 VBA XML",
    ".pptm": "Impress MS PowerPoint 2007 XML VBA",
}


class DocumentRejectedError(AccessError):
    """The structural validator refused the document. `reasons` are fixed plain-language sentences."""

    def __init__(self, result: Result) -> None:
        super().__init__("document_rejected")
        self.reasons = result.reasons()
        self.finding_codes = sorted({finding.code for finding in result.findings})


class SessionProblem(AccessError):
    """A working-copy operation failed for a fixed, explainable reason (conflict, macros, locked, ...)."""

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
        network_guard: NetworkGuard | None = None, workcopy_root: Path | None = None,
        restricted_launcher: EditorLauncher | None = None,
    ) -> None:
        self.engine = engine
        # Recovery data lives here, never in the temporary folder that is emptied at start.
        self.workcopies = WorkCopies(workcopy_root or editor_profiles.with_name(editor_profiles.name + "-workcopies"))
        self.network_guard = network_guard or NetworkGuard(engine.program)
        self.editor_profiles = editor_profiles
        self.profile_template = editor_profiles.with_name("engine-template")
        self.temp_root = temp_root
        self._launcher = launcher
        self._restricted_override = restricted_launcher
        # Text waiting to be written into a document. Held in memory only, so it never reaches the job database.
        self._contents: dict[str, dict[str, object]] = {}
        self._contents_lock = threading.Lock()
        # Only tests, with documents they generate themselves, set this on an instance.
        self.opening_enabled = OPENING_USER_FILES_ENABLED

    def network_protection(self) -> NetworkProtection:
        # Never authorize a launch from an earlier status query. Rules can change while a spare waits.
        return self.network_guard.status(refresh=True)

    def open_in_editor(self, document: Path) -> str:
        """Opens a PRIVATE WORKING COPY of a file chosen by the user. Returns the session id.

        Refused unless opening is enabled AND network protection is verified. The original is only read.
        """
        if not self.opening_enabled:
            raise AccessError("opening_disabled")
        # Fail safe, checked first so that nothing is copied or validated without protection.
        if not self.network_protection().protected:
            raise AccessError("network_protection_missing")
        path = validate_document_path(str(document))
        try:
            session = self.workcopies.open(path)
        except SessionRejected as rejected:
            raise DocumentRejectedError(rejected.result) from None
        except SessionError as error:
            raise SessionProblem(error.code) from None
        try:
            self._launch(
                self.workcopies.copy_path(session), expected_sha256=self.workcopies.copy_sha256(session),
                input_filter=INPUT_FILTERS[path.suffix.lower()], recorded=path,
            )
        except (AccessError, JobFailed):
            # An editor that never started leaves nothing to recover: drop an unchanged session.
            with contextlib.suppress(SessionError):
                self.workcopies.discard(session, confirm=True)
            raise
        return session

    # --- working-copy operations (explicit user actions) -----------------------------------------------------------

    def sessions(self) -> list[Summary]:
        return self.workcopies.list()

    def reopen_session(self, session_id: str) -> None:
        """Opens an existing working copy again (for example after a restart)."""
        if not self.opening_enabled:
            raise AccessError("opening_disabled")
        if not self.network_protection().protected:
            raise AccessError("network_protection_missing")
        try:
            copy = self.workcopies.copy_path(session_id)
            input_filter = INPUT_FILTERS.get(copy.suffix.lower())
            if input_filter is None:
                raise SessionError("unsupported_session")
            # The copy may hold the user's saved edits, so it is checked again as it is NOW, and exactly the
            # validated bytes are opened.
            result = self.workcopies.validate_copy(session_id)
        except SessionError as error:
            raise SessionProblem(error.code) from None
        except SessionRejected as rejected:
            raise DocumentRejectedError(rejected.result) from None
        self._launch(
            copy, expected_sha256=result.sha256, input_filter=input_filter,
            recorded=self.workcopies.original_path(session_id),
        )

    def save_back(self, session_id: str, replace_modified_original: bool = False) -> str:
        try:
            return self.workcopies.save_back(session_id, replace_modified_original=replace_modified_original)
        except SessionRejected as rejected:
            raise DocumentRejectedError(rejected.result) from None
        except SessionError as error:
            raise SessionProblem(error.code) from None

    def save_as(self, session_id: str, target: Path) -> Path:
        try:
            return self.workcopies.save_as(session_id, target)
        except SessionRejected as rejected:
            raise DocumentRejectedError(rejected.result) from None
        except SessionError as error:
            raise SessionProblem(error.code) from None

    def check_exportable(self, session_id: str) -> None:
        """Everything that refuses an export, checked before the user is asked where to save it.

        The same gates as "open again": the working copy may hold edits, and LibreOffice has to read it.
        """
        if not self.opening_enabled:
            raise AccessError("opening_disabled")
        if not self.network_protection().protected:
            raise AccessError("network_protection_missing")
        try:
            copy = self.workcopies.copy_path(session_id)
            # The hardened headless profile does not load charts, so a PDF of such a file would silently lack them.
            with zipfile.ZipFile(copy) as package:
                if any("/charts/chart" in name for name in package.namelist()):
                    raise SessionError("pdf_would_lose_charts")
        except SessionError as error:
            raise SessionProblem(error.code) from None
        except (OSError, zipfile.BadZipFile):
            raise SessionProblem("save_failed") from None

    def export_session_pdf(self, session_id: str, target: Path) -> Path:
        """Writes a PDF of the working copy as last saved to a NEW file. The copy and the original are only read."""
        self.check_exportable(session_id)
        checked = validate_output_path(str(target), ".pdf")
        try:
            copy = self.workcopies.copy_path(session_id)
            result = self.workcopies.validate_copy(session_id)
        except SessionError as error:
            raise SessionProblem(error.code) from None
        except SessionRejected as rejected:
            raise DocumentRejectedError(rejected.result) from None
        workdir = ensure_private_directory(self.temp_root / f"job-export-{secrets.token_hex(8)}")
        try:
            source = workdir / f"input{copy.suffix.lower()}"
            shutil.copyfile(copy, source)
            if file_digest(source) != result.sha256:
                raise SessionProblem("copy_changed")
            output = export_pdf(
                self.engine, source, INPUT_FILTERS[source.suffix], workdir, threading.Event(),
                time.monotonic() + CREATE_TIMEOUT_SECONDS, self.profile_template,
            )
            with atomic_output(checked) as partial:
                shutil.copyfile(output, partial)
        except FileExistsError:
            raise SessionProblem("target_exists") from None
        except OSError:
            raise SessionProblem("save_failed") from None
        finally:
            remove_workdir(workdir)
        return checked

    def discard_session(self, session_id: str, confirm: bool) -> None:
        try:
            self.workcopies.discard(session_id, confirm=confirm)
        except SessionError as error:
            raise SessionProblem(error.code) from None

    def _launch(
        self, document: Path, expected_sha256: str | None = None, input_filter: str | None = None,
        recorded: Path | None = None,
    ) -> None:
        """The document is validated again immediately before the editor is started on it.

        With `expected_sha256`, the file must still be the bytes this application wrote (review J4).
        For a working copy the race is harmless: the copy is private and its hash was recorded when it was made.
        """
        # Every editor launch, a blank document included, needs verified network protection (owner decision 2026-12-02):
        # LibreOffice's own settings do not stop every request, and a user can open anything inside its window.
        if not self.network_protection().protected:
            raise AccessError("network_protection_missing")
        path = validate_document_path(str(document))
        if expected_sha256 is not None and file_digest(path) != expected_sha256:
            raise AccessError("file_changed")
        launcher = self._restricted_launcher() if self._in_working_copy(path) else self._launcher
        if input_filter is None:
            launcher(self.engine, self.editor_profiles, path)
        else:
            launcher(self.engine, self.editor_profiles, path, input_filter)
        # Recent lists the user's own file, never the private working copy.
        recent.record_opened(recorded or path)

    @property
    def _isolated(self) -> bool:
        """With the product's own launcher on Windows a document is edited in the restricted editor, on its private
        working copy (ADR 0005, D3). A launcher a test has put in its place stands in for both."""
        return self._restricted_override is None and self._launcher is launch_editor and sys.platform == "win32"

    def _restricted_launcher(self) -> EditorLauncher:
        if self._restricted_override is not None:
            return self._restricted_override
        return launch_restricted_editor if self._isolated else self._launcher

    def _in_working_copy(self, path: Path) -> bool:
        return path.parent.name == "working" and path.parent.parent.parent == self.workcopies.root

    def _launch_created(self, target: Path, written: str) -> None:
        """The document this application just made, in the restricted editor, on a private working copy.

        The user's file is not edited in place: "Save to the original" in the application writes it back. Not
        available (a test's launcher, or a platform without the restricted launcher): as before.
        """
        if not self._isolated:
            self._launch(target, expected_sha256=written)
            return
        if not self.network_protection().protected:
            raise AccessError("network_protection_missing")
        if file_digest(validate_document_path(str(target))) != written:
            raise AccessError("file_changed")
        try:
            session = self.workcopies.open(target)
        except (SessionRejected, SessionError):
            raise JobFailed("editor_not_started") from None
        try:
            self._launch(
                self.workcopies.copy_path(session), expected_sha256=self.workcopies.copy_sha256(session),
                input_filter=INPUT_FILTERS[target.suffix.lower()], recorded=target,
            )
        except (AccessError, JobFailed):
            with contextlib.suppress(SessionError):
                self.workcopies.discard(session, confirm=True)
            raise

    def open_recent(self, recent_id: int) -> tuple[str, str]:
        if not self.opening_enabled:
            raise AccessError("opening_disabled")
        entry = RecentFile.objects.filter(pk=recent_id).first()
        if entry is None:
            raise AccessError("unknown_document")
        return str(entry.name), self.open_in_editor(Path(entry.path))

    def create_kind(self) -> JobKind:
        # A queued request must not create files or open windows after a restart the user did not expect.
        return JobKind(CREATE_KIND, timeout_seconds=CREATE_TIMEOUT_SECONDS, handler=self._create, resumable=False)

    def generate_kind(self) -> JobKind:
        return JobKind(GENERATE_KIND, timeout_seconds=CREATE_TIMEOUT_SECONDS, handler=self._generate, resumable=False)

    def submit_generation(self, manager: JobManager, content: dict[str, object], target: Path) -> Job:
        """Raises QueueFull. The job record holds only a random reference to the text."""
        reference = secrets.token_hex(16)
        # Held across the submit, so that clearing never mistakes another request's text for an abandoned one.
        # The job handler takes this lock only to remove its own entry.
        with self._contents_lock:
            self._drop_abandoned_contents()
            self._contents[reference] = content
            try:
                return manager.submit(GENERATE_KIND, {"type": "writer", "target": str(target), "content": reference})
            except Exception:
                del self._contents[reference]
                raise

    def _drop_abandoned_contents(self) -> None:
        """A job cancelled while queued never takes its text. Text that a live job still needs is never dropped."""
        if not self._contents:
            return
        live = {
            params.get("content")
            for params in Job.objects.filter(kind=GENERATE_KIND, state__in=ACTIVE_STATES).values_list(
                "params", flat=True
            )
        }
        for reference in [key for key in self._contents if key not in live]:
            del self._contents[reference]

    def _generate(self, context: JobContext) -> dict[str, Any]:
        with self._contents_lock:
            content = self._contents.pop(context.params["content"], None)
        if content is None:
            raise JobFailed("content_unavailable")
        return self._create(context, content)

    def _create(self, context: JobContext, content: dict[str, object] | None = None) -> dict[str, Any]:
        document_type = context.params["type"]
        workdir = ensure_private_directory(self.temp_root / f"job-{context.job_id}")
        started = time.monotonic()
        try:
            output, timings = create_blank_document(
                self.engine, document_type, workdir, context.job_id, context.stop,
                started + CREATE_TIMEOUT_SECONDS, context.progress, content, self.profile_template,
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
            # The one file that may be opened while opening is disabled: the document this application made just now.
            self._launch_created(target, written)
            result["editor_started"] = True
        except (JobFailed, AccessError):
            log_event(logger, "editor_not_started", logging.ERROR)
            result["editor_started"] = False
        return result
