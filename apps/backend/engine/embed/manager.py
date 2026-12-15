"""The document being edited inside the application window: start, status, commands, Save, PDF, close (ADR 0009).

One document at a time (a second one would need its own isolated editor and a memory decision; it is refused, not
queued). Nothing here blocks on the editor for longer than a fixed bound, and `status()` never waits on it: the
document state comes from a background poll.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.atomic import atomic_output
from core.document_access import AccessError, validate_output_path
from engine.embed.broker import BrokerError, EditorBroker
from engine.embed.host import EditorHost, HostState, Region
from engine.embed.session import KINDS, EmbeddedSession, SessionError
from engine.embed.windows import WindowsEditorHost
from engine.service import EngineService

logger = logging.getLogger("ioai.embed")
SUFFIX = {"writer": ".docx", "sheets": ".xlsx", "slides": ".pptx"}
POLL_SECONDS = 1.0
POLL_TIMEOUT = 3.0
COMMANDS = (
    "undo", "redo", "cut", "copy", "paste", "select_all", "bold", "italic", "underline", "align_left",
    "align_center", "align_right", "justify", "bullets", "numbering", "font_name", "font_size", "insert_table",
)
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


def _broker_of(session: EmbeddedSession) -> EditorBroker:
    broker = session.broker
    if broker is None:
        raise EditorProblem("no_document", 409)
    return broker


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
            if self._session is not None:
                raise EditorBusy
            session = EmbeddedSession(
                service.engine, service.editor_profiles, service.editor_profiles.with_name("untitled"),
                self._shell_handle, self._make_host,
            )
            self._session = session
            self._state, self._reason, self._kind = "starting", "", kind
            self._document, self._destination, self._digest, self._timings = None, None, "", {}
            self._stop = threading.Event()
        threading.Thread(target=self._open, args=(session, kind, region), daemon=True, name="embedded-open").start()

    def _open(self, session: EmbeddedSession, kind: str, region: Region) -> None:
        try:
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
                "total": timings.shown, "editor": timings.editor_started, "broker": timings.broker_connected,
                "document": timings.document_created, "placed": timings.placed,
            }
            self._poller = threading.Thread(
                target=self._poll, args=(session, self._stop), daemon=True, name="embedded-poll"
            )
            self._poller.start()

    def _poll(self, session: EmbeddedSession, stop: threading.Event) -> None:
        """Keeps the document state fresh so that `status()` never waits on the editor."""
        last_attach = 0.0
        while not stop.wait(POLL_SECONDS):
            broker = session.broker
            if broker is None:
                return
            try:
                document = broker.call("state", timeout=POLL_TIMEOUT)
            except BrokerError as error:
                if error.code == "timeout" or broker.broken:
                    with self._lock:
                        self._document = None
                    now = time.monotonic()
                    host = session.host
                    # A broker that timed out was ended; a new one attaches once the editor answers again.
                    answering = host is not None and host.status().state is not HostState.UNRESPONSIVE
                    if now - last_attach > 5.0 and answering:
                        last_attach = now
                        session.reattach()
                continue
            with self._lock:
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
            if session is None or self._state != "ready" or session.broker is None:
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
        broker = _broker_of(session)
        try:
            broker.call("dispatch", {"name": name, "arguments": arguments}, timeout=5.0)
        except BrokerError as error:
            raise self._problem(error) from error

    @staticmethod
    def _problem(error: BrokerError) -> EditorProblem:
        if error.code in ("timeout", "broker_ended"):
            return EditorProblem("editor_not_answering", 504)
        if error.code in ("bad_arguments", "unknown_command", "bad_name", "bad_kind"):
            return EditorProblem(error.code, 400)
        return EditorProblem("editor_error", 502)

    # --- save, export, close -----------------------------------------------------------------------------------

    def save(self, picker: Picker | None) -> str:
        """The product's own Save: first time it asks where with the application's dialog. Returns saved|cancelled."""
        session = self._ready()
        broker = _broker_of(session)
        suffix = SUFFIX[session.kind]
        try:
            if self._destination is None:
                if picker is None:
                    raise EditorProblem("dialog_unavailable", 503)
                raw = picker(suffix)
                if raw is None:
                    return "cancelled"
                target = validate_output_path(raw, suffix)
                broker.call("store_as", {"name": "document"}, timeout=60.0)
                self._publish(session.working / ("document" + suffix), target, overwrite=False)
                with self._lock:
                    self._destination, self._digest = target, _digest(target)
                return "saved"
            target = self._destination
            if not target.is_file() or _digest(target) != self._digest:
                # Somebody else changed or removed the file this document was saved to: never overwritten silently.
                raise EditorProblem("destination_changed", 409)
            broker.call("store", timeout=60.0)
            self._publish(session.working / ("document" + suffix), target, overwrite=True)
            with self._lock:
                self._digest = _digest(target)
            return "saved"
        except AccessError as error:
            raise EditorProblem(error.code, 409 if error.code == "target_exists" else 400) from error
        except BrokerError as error:
            raise self._problem(error) from error
        except OSError as error:
            raise EditorProblem("write_failed", 500) from error

    @staticmethod
    def _publish(source: Path, target: Path, *, overwrite: bool) -> None:
        with atomic_output(target, overwrite=overwrite) as temporary:
            shutil.copyfile(source, temporary)

    def export_pdf(self, picker: Picker | None) -> str:
        session = self._ready()
        broker = _broker_of(session)
        if picker is None:
            raise EditorProblem("dialog_unavailable", 503)
        try:
            raw = picker(".pdf")
            if raw is None:
                return "cancelled"
            target = validate_output_path(raw, ".pdf")
            broker.call("export_pdf", {"name": "export"}, timeout=120.0)
            self._publish(session.working / "export.pdf", target, overwrite=False)
            return "saved"
        except AccessError as error:
            raise EditorProblem(error.code, 409 if error.code == "target_exists" else 400) from error
        except BrokerError as error:
            raise self._problem(error) from error
        except OSError as error:
            raise EditorProblem("write_failed", 500) from error

    def close(self, discard: bool) -> None:
        """Closes the document. With unsaved changes it refuses unless `discard` (the page asks the person first)."""
        with self._lock:
            session, document = self._session, self._document
        if session is None:
            return
        if not discard and document is None and session.broker is not None:
            # The poller has not reported yet (a document closed right after opening): ask once, with a short bound.
            # An editor that does not answer stays "unknown", which is treated as unsaved.
            try:
                document = session.broker.call("state", timeout=2.0)
            except BrokerError:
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
            session, self._session, self._state = self._session, None, "none"
            self._stop.set()
        if session is not None:
            session.close()
