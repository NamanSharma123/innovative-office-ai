"""The document being edited inside the application window: start, status, commands, Save, PDF, close (ADR 0009).

One document at a time (a second one would need its own isolated editor and a memory decision; it is refused, not
queued). Nothing here blocks on the editor for longer than a fixed bound, and `status()` never waits on it: the
document state comes from a background poll.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core import memory_budget
from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from engine.editor_agent import DISPATCH
from engine.embed.agent import AgentError, EditorAgent
from engine.embed.host import EditorHost, HostState, Region
from engine.embed.session import KINDS, EmbeddedSession, SessionError
from engine.embed.windows import WindowsEditorHost
from engine.service import EngineService
from jobs import recent

logger = logging.getLogger("ioai.embed")
SUFFIX = {"writer": ".docx", "sheets": ".xlsx", "slides": ".pptx"}
POLL_SECONDS = 1.0
POLL_TIMEOUT = 3.0
# A spare editor, started ahead of the next new document. It is kept only while the computer can spare its memory and
# only for a while; it has never held a document, and it is used for one document at most.
SPARE_NEED_BYTES = 450 * memory_budget.MB
SPARE_IDLE_SECONDS = 240.0
SPARE_CHECK_SECONDS = 5.0
COMMANDS = tuple(DISPATCH)
Picker = Callable[[str], str | None]


class EditorBusy(Exception):
    """A document is already open: one at a time."""


class EditorRefused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EditorProblem(Exception):
    """A fixed reason for the page: `code` is one of a short list, never a path or text from a document."""

    def __init__(self, code: str, status: int = 409) -> None:
        super().__init__(code)
        self.code, self.status = code, status


def _agent_of(session: EmbeddedSession) -> EditorAgent:
    agent = session.agent
    if agent is None:
        raise EditorProblem("no_document", 409)
    return agent


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class EmbeddedEditors:
    def __init__(
        self, service: EngineService, shell_handle: Callable[[], int | None],
        make_host: Callable[[Callable[[], int | None]], EditorHost] | None = None,
    ) -> None:
        self._service, self._shell_handle = service, shell_handle
        self._make_host = make_host or (lambda pid: WindowsEditorHost(shell_handle, pid))
        self._lock = threading.RLock()
        self._session: EmbeddedSession | None = None
        self._state, self._reason, self._kind = "none", "", ""
        self._document: dict[str, Any] | None = None
        self._destination: Path | None = None
        self._digest = ""
        self._timings: dict[str, float] = {}
        self._poller: threading.Thread | None = None
        self._stop = threading.Event()
        self._saving = threading.Lock()
        self._spare: EmbeddedSession | None = None
        self._spare_stop = threading.Event()
        self._closing = False

    # --- the spare editor --------------------------------------------------------------------------------------

    def _new_session(self) -> EmbeddedSession:
        service = self._service
        return EmbeddedSession(
            service.engine, service.editor_profiles, service.editor_profiles.with_name("untitled"),
            self._shell_handle, self._make_host,
        )

    def warm(self) -> None:
        """Starts a spare editor in the background if that is allowed and this computer has room for it. Never an
        error: without a spare the next document simply opens cold."""
        service = self._service
        if service.engine.state != "available" or not service.network_protection().protected:
            return
        if not memory_budget.fits(SPARE_NEED_BYTES, memory_budget.snapshot()):
            return
        with self._lock:
            if self._closing or self._spare is not None or self._session is not None:
                return
            spare = self._spare = self._new_session()
            stop = self._spare_stop = threading.Event()
        threading.Thread(target=self._keep_spare, args=(spare, stop), daemon=True, name="embedded-spare").start()

    def _keep_spare(self, spare: EmbeddedSession, stop: threading.Event) -> None:
        try:
            spare.prepare()
        except SessionError:
            logger.info("spare_editor_not_prepared")
            with self._lock:
                if self._spare is spare:
                    self._spare = None
            return
        deadline = time.monotonic() + SPARE_IDLE_SECONDS
        while not stop.wait(SPARE_CHECK_SECONDS):
            if time.monotonic() > deadline or not spare.alive() or not memory_budget.fits(0, memory_budget.snapshot()):
                break
        with self._lock:
            if self._spare is not spare:
                return  # it was taken for a document, or already dropped
            self._spare = None
        spare.close()

    def _take_spare(self) -> EmbeddedSession | None:
        """Called with the lock held. A spare that is still starting is taken too: waiting for it is faster."""
        spare, self._spare = self._spare, None
        self._spare_stop.set()
        return spare

    # --- start and status --------------------------------------------------------------------------------------

    def start(self, kind: str, region: Region) -> None:
        if kind not in KINDS:
            raise EditorProblem("bad_kind", 400)
        service = self._service
        if service.engine.state != "available" or service.engine.program is None:
            raise EditorRefused("engine_unavailable")
        if not service.network_protection().protected:
            # The same rule as every editor start: not before the network protection is verified.
            raise EditorRefused("network_protection_missing")
        with self._lock:
            if self._closing:
                raise EditorRefused("editor_ended")
            if self._session is not None:
                raise EditorBusy
            session = self._take_spare() or self._new_session()
            self._session = session
            self._state, self._reason, self._kind = "starting", "", kind
            self._document, self._destination, self._digest, self._timings = None, None, "", {}
            self._stop = threading.Event()
        threading.Thread(target=self._open, args=(session, kind, region), daemon=True, name="embedded-open").start()

    def _open(self, session: EmbeddedSession, kind: str, region: Region) -> None:
        try:
            try:
                timings = session.open_untitled(kind, region)
            except SessionError as error:
                if error.code != "editor_ended":
                    raise
                # The spare had died while it waited. One cold start instead.
                session.close()
                fresh = self._new_session()
                with self._lock:
                    if self._session is not session:
                        return
                    self._session = session = fresh
                timings = session.open_untitled(kind, region)
        except SessionError as error:
            with self._lock:
                if self._session is session:
                    self._session, self._state, self._reason = None, "failed", error.code
            return
        with self._lock:
            if self._session is not session:  # closed while it was opening
                session.close()
                return
            self._state = "ready"
            self._timings = {
                "total": timings.shown, "editor": timings.editor_started, "agent": timings.agent_ready,
                "document": timings.document_created, "placed": timings.placed,
            }
            self._poller = threading.Thread(
                target=self._poll, args=(session, self._stop), daemon=True, name="embedded-poll"
            )
            self._poller.start()

    def _poll(self, session: EmbeddedSession, stop: threading.Event) -> None:
        """Keeps the document state fresh so that `status()` never waits on the editor."""
        while not stop.wait(POLL_SECONDS):
            agent = session.agent
            if agent is None:
                return
            try:
                agent.verify_running()
            except AgentError:
                with self._lock:
                    if self._session is not session or stop.is_set():
                        return
                    self._state, self._reason, self._document = "failed", "editor_not_isolated", None
                    self._session = None
                    stop.set()
                session.stop_untrusted()
                return
            try:
                document = agent.call("state", timeout=POLL_TIMEOUT)
            except AgentError:
                document = None  # unknown, which counts as unsaved
            with self._lock:
                if self._session is not session or stop.is_set():
                    return
                self._document = document

    def status(self) -> dict[str, Any]:
        with self._lock:
            session, state, reason = self._session, self._state, self._reason
            document, destination = self._document, self._destination
        result: dict[str, Any] = {
            "state": state, "reason": reason, "kind": self._kind, "timings": dict(self._timings),
            "title": destination.name if destination is not None else "Untitled",
            "modified": None if document is None else bool(document["modified"]),
        }
        agent = session.agent if session is not None and state == "ready" else None
        request = agent.take_request() if agent is not None else None
        if request is not None:
            # Ctrl+S, File > Save As and the like, given inside the editor: the page runs the product's own action.
            result["request"] = request
        if session is not None and state == "ready":
            host = session.status()
            if host.state is HostState.UNRESPONSIVE:
                result.update(state="unresponsive", reason=host.reason, seconds=round(host.unresponsive_seconds, 1))
            elif host.state in (HostState.CLOSED, HostState.FAILED):
                result.update(state="failed", reason=host.reason or "editor_ended")
        return result

    # --- what the page may ask ---------------------------------------------------------------------------------

    def _ready(self) -> EmbeddedSession:
        with self._lock:
            session = self._session
            if session is None or self._state != "ready" or session.agent is None:
                raise EditorProblem("no_document", 409)
            return session

    def set_region(self, region: Region) -> None:
        with self._lock:
            session = self._session
        if session is not None:
            session.set_region(region)

    def set_overlay(self, overlay_open: bool) -> None:
        with self._lock:
            session = self._session
        if session is not None and session.host is not None:
            session.host.set_overlay_open(overlay_open)

    def command(self, name: str, arguments: dict[str, Any]) -> None:
        if name not in COMMANDS:
            raise EditorProblem("unknown_command", 400)
        session = self._ready()
        agent = _agent_of(session)
        try:
            agent.call("dispatch", {"name": name, "arguments": arguments}, timeout=5.0)
        except AgentError as error:
            raise self._problem(error) from error

    @staticmethod
    def _problem(error: AgentError) -> EditorProblem:
        if error.code in ("timeout", "editor_ended"):
            return EditorProblem("editor_not_answering", 504)
        if error.code in ("bad_arguments", "unknown_command", "bad_name", "bad_kind"):
            return EditorProblem(error.code, 400)
        return EditorProblem("editor_error", 502)

    # --- save, export, close -----------------------------------------------------------------------------------

    def _ask(self, session: EmbeddedSession, picker: Picker | None, suffix: str) -> Path | None:
        """The application's save dialog. The editor is hidden meanwhile, so it cannot cover the dialog."""
        if picker is None:
            raise EditorProblem("dialog_unavailable", 503)
        host = session.host
        if host is not None:
            host.set_overlay_open(True)
        try:
            raw = picker(suffix)
        finally:
            if host is not None:
                host.set_overlay_open(False)
        return None if raw is None else validate_output_path(raw, suffix)

    def save(self, picker: Picker | None, *, save_as: bool = False) -> str:
        """The product's own Save and Save As. Returns saved|cancelled.

        The editor writes into its private folder, the application moves the result into place atomically, and only
        then is the document told that it is saved: a failed or cancelled Save leaves it marked as unsaved."""
        session = self._ready()
        agent = _agent_of(session)
        suffix = SUFFIX[session.kind]
        if not self._saving.acquire(blocking=False):
            raise EditorProblem("save_in_progress", 409)
        try:
            with self._lock:
                target, known = self._destination, self._digest
            new_destination = save_as or target is None
            if new_destination:
                target = self._ask(session, picker, suffix)
                if target is None:
                    return "cancelled"
            elif target is None or not self._unchanged(target, known):
                # Somebody else changed or removed the file this document was saved to: never overwritten silently.
                raise EditorProblem("destination_changed", 409)
            elif not os.access(target, os.W_OK):
                raise EditorProblem("read_only", 409)
            agent.call("store_copy", {"name": "document"}, timeout=60.0)
            agent.verify_running()
            digest = self._publish(session.working / ("document" + suffix), target,
                                   expected=None if new_destination else known)
            with self._lock:
                self._destination, self._digest = target, digest
                self._document = None
            agent.call("mark_saved", timeout=5.0)
            self._register_recent(target)
            return "saved"
        except AccessError as error:
            raise EditorProblem(error.code, 409 if error.code == "target_exists" else 400) from error
        except AgentError as error:
            raise self._problem(error) from error
        except OSError as error:
            raise EditorProblem("write_failed", 500) from error
        finally:
            self._saving.release()

    @staticmethod
    def _register_recent(target: Path) -> None:
        """The saved file (the person's own, never the private working copy) goes onto the Recent list. The file is
        already safely written: a failure to update the list is logged and never turns a good Save into an error."""
        try:
            recent.record_opened(target)
        except Exception:
            logger.warning("recent_list_not_updated")

    @staticmethod
    def _unchanged(target: Path, digest: str) -> bool:
        try:
            return validate_document_path(str(target)) == target and _digest(target) == digest
        except (AccessError, OSError):
            return False

    @staticmethod
    def _publish(source: Path, target: Path, *, expected: str | None) -> str:
        # The editor can write the working directory. Do not trust its choice of a filesystem object.
        if validate_document_path(str(source)) != source or source.lstat().st_nlink != 1:
            raise AccessError("special_file")
        if expected is None:
            if validate_output_path(str(target), source.suffix) != target:
                raise AccessError("invalid_path")
        elif not EmbeddedEditors._unchanged(target, expected):
            raise EditorProblem("destination_changed", 409)
        with atomic_output(target, overwrite=expected is not None) as temporary:
            with source.open("rb") as reader, temporary.open("wb") as writer:
                info = os.fstat(reader.fileno())
                if info.st_nlink != 1 or not os.path.samestat(info, source.lstat()):
                    raise AccessError("special_file")
                shutil.copyfileobj(reader, writer)
            digest = _digest(temporary)
            if expected is not None and not EmbeddedEditors._unchanged(target, expected):
                raise EditorProblem("destination_changed", 409)
        return digest

    def export_pdf(self, picker: Picker | None) -> str:
        session = self._ready()
        agent = _agent_of(session)
        try:
            target = self._ask(session, picker, ".pdf")
            if target is None:
                return "cancelled"
            agent.call("export_pdf", {"name": "export"}, timeout=120.0)
            agent.verify_running()
            self._publish(session.working / "export.pdf", target, expected=None)
            return "saved"
        except AccessError as error:
            raise EditorProblem(error.code, 409 if error.code == "target_exists" else 400) from error
        except AgentError as error:
            raise self._problem(error) from error
        except OSError as error:
            raise EditorProblem("write_failed", 500) from error

    def close(self, discard: bool) -> None:
        """Closes the document. With unsaved changes it refuses unless `discard` (the page asks the person first)."""
        with self._lock:
            session, document = self._session, self._document
        if session is None:
            return
        if not discard and document is None and session.agent is not None:
            # The poller has not reported yet (a document closed right after opening): ask once, with a short bound.
            # An editor that does not answer stays "unknown", which is treated as unsaved.
            try:
                document = session.agent.call("state", timeout=2.0)
            except AgentError:
                document = None
        with self._lock:
            if self._session is not session:
                return
            if not discard and (document is None or document["modified"]):
                raise EditorProblem("unsaved_changes", 409)
            self._session, self._state, self._reason = None, "none", ""
            self._stop.set()
        session.close()

    def shutdown(self) -> None:
        with self._lock:
            self._closing = True
            spare = self._take_spare()
            session, self._session, self._state = self._session, None, "none"
            self._stop.set()
        if spare is not None:
            spare.close()
        if session is not None:
            session.close()
