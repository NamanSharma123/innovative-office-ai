"""The document being edited inside the application window: start, status, commands, Save, PDF, close (ADR 0009).

Several documents can be open at once. Each one has its own isolated editor process, private working folder and UNO
pipe (a `Slot`); nothing is shared between them. Only the active document is visible: the others are parked (their
window hidden, nothing closed, nothing saved), so switching never asks to save. A new document is admitted only while
the number is below `MAX_DOCUMENTS` and this computer has room for another editor. Commands, Save and PDF export act
on the active document only, so a dialog can never be shown over the wrong one. Nothing here blocks on the editor for
longer than a fixed bound, and `status()` never waits on it: the document state comes from a background poll.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
from django.conf import settings

from core import app_settings, memory_budget, process_memory
from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.logging_config import log_event
from engine.autosave import AutosaveError, AutosaveStore, Item
from engine.editor_agent import DISPATCH
from engine.embed.agent import AgentError, EditorAgent
from engine.embed.host import EditorHost, HostState, Region
from engine.embed.session import KINDS, EmbeddedSession, SessionError
from engine.embed.windows import WindowsEditorHost
from engine.service import EngineService
from engine.validator import validate_isolated
from engine.workcopy import SessionError as WorkcopyError
from engine.workcopy import SessionRejected
from jobs import recent

logger = logging.getLogger("ioai.embed")
SUFFIX = {"writer": ".docx", "sheets": ".xlsx", "slides": ".pptx"}
KIND_OF_SUFFIX = {suffix: kind for kind, suffix in SUFFIX.items()}
OPEN_SUFFIXES = tuple(KIND_OF_SUFFIX)
POLL_SECONDS = 1.0
POLL_TIMEOUT = 3.0
# A spare editor, started ahead of the next new document. It is kept only while the computer can spare its memory and
# only for a while; it has never held a document, and it is used for one document at most.
SPARE_NEED_BYTES = 450 * memory_budget.MB
# What one more editor needs is taken from the editors already running (their private bytes, measured on this
# computer), with a margin, inside fixed bounds. First measurement (installed alpha, Windows 11, LibreOffice 26.8.3):
# a Writer editor held 179 MB private and 231 MB working set. The bounds are not a promise, and the reserve that is
# always left to Windows and the person's other programs (`memory_budget.reserve`) is not reduced by this.
DOCUMENT_FLOOR_BYTES = 250 * memory_budget.MB
DOCUMENT_CEILING_BYTES = 450 * memory_budget.MB
OBSERVED_MARGIN = 1.5
MAX_DOCUMENTS = 4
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


class DocumentRefused(Exception):
    """The file was read and judged unsafe or unsupported. `reasons` are fixed sentences for the person."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("document_refused")
        self.reasons = reasons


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


@dataclass(frozen=True)
class Opened:
    """A file the person chose, after it was copied once and validated. Only the private copy is ever opened."""

    original: Path
    copy: Path
    sha256: str
    session_id: str


class Slot:
    """Everything that belongs to one open document. Nothing here is shared with another document."""

    def __init__(self, kind: str) -> None:
        self.id = "doc-" + secrets.token_hex(8)
        self.kind = kind
        self.session: EmbeddedSession | None = None
        self.state, self.reason = "starting", ""
        self.document: dict[str, Any] | None = None
        self.destination: Path | None = None
        self.digest = ""
        self.timings: dict[str, float] = {}
        self.poller: threading.Thread | None = None
        self.stop = threading.Event()
        self.saving = threading.Lock()
        self.number = 0  # for "Untitled 2"
        self.workcopy = ""  # the private working-copy record of a document that was opened from a file
        self.origin = "new"  # "opened" for a file the person chose: recovery then needs opening to be enabled
        self.autosaved_at = ""
        self.autosaved_mono = 0.0
        self.unsaved_recovery = False  # restored from a snapshot: unsaved until it is saved under a name
        self.recovered_from = ""  # the snapshot kept until this document has a snapshot or a saved file of its own
        self.title_override = ""
        self.hidden_since: float | None = None  # when its window last stopped being the one in view
        self.trimmed = False  # its memory was given back since it was hidden

    @property
    def title(self) -> str:
        if self.destination is not None:
            return self.destination.name
        if self.title_override:
            return self.title_override
        return "Untitled" if self.number <= 1 else f"Untitled {self.number}"


class EmbeddedEditors:
    def __init__(
        self, service: EngineService, shell_handle: Callable[[], int | None],
        make_host: Callable[[Callable[[], int | None]], EditorHost] | None = None,
    ) -> None:
        self._service, self._shell_handle = service, shell_handle
        self._make_host = make_host or (lambda pid: WindowsEditorHost(shell_handle, pid))
        self._lock = threading.RLock()
        self._slots: dict[str, Slot] = {}  # in the order of the tabs
        self._active: str | None = None
        self._region: Region | None = None  # the last place the page asked for, given to a document that becomes active
        self._overlay = False
        self._counter = 0
        self._spare: EmbeddedSession | None = None
        self._spare_stop = threading.Event()
        self._closing = False
        memory_budget.ledger.documents_open = lambda: len(self._slots)
        self._trimmer: Callable[[int], int] = process_memory.trim_tree
        self._autosave: AutosaveStore | None = None
        self._autosave_stop = threading.Event()
        self._autosave_thread: threading.Thread | None = None

    # --- the active document, under the names the single-document code and its tests use ------------------------

    def _current(self) -> Slot | None:
        slot = self._slots.get(self._active) if self._active else None
        return slot

    @property
    def _session(self) -> EmbeddedSession | None:
        slot = self._current()
        return None if slot is None else slot.session

    @_session.setter
    def _session(self, value: EmbeddedSession | None) -> None:
        with self._lock:
            slot = self._current()
            if slot is None:
                slot = self._add(value.kind if value is not None else "writer")
            slot.session = value

    @property
    def _state(self) -> str:
        slot = self._current()
        return "none" if slot is None else slot.state

    @_state.setter
    def _state(self, value: str) -> None:
        with self._lock:
            slot = self._current() or self._add("writer")
            slot.state = value

    def _add(self, kind: str) -> Slot:
        """Called with the lock held."""
        slot = Slot(kind)
        self._counter += 1
        slot.number = sum(1 for other in self._slots.values() if other.kind == kind and other.destination is None) + 1
        self._slots[slot.id] = slot
        self._active = slot.id
        self._ensure_autosave()
        return slot

    # --- autosave and recovery ----------------------------------------------------------------------------------

    AUTOSAVE_TICK = 5.0
    # A document that has been out of view this long gives its physical memory back (the work stays as it is).
    TRIM_AFTER_SECONDS = 30.0
    SHUTDOWN_SNAPSHOT_SECONDS = 8.0

    def store(self) -> AutosaveStore:
        with self._lock:
            if self._autosave is None:
                profiles = self._service.editor_profiles
                self._autosave = AutosaveStore(profiles.with_name(profiles.name + "-autosave"))
            return self._autosave

    @staticmethod
    def autosave_seconds() -> int:
        return app_settings.load(Path(settings.IOAI_DATA_DIR)).autosave_minutes * 60

    def _ensure_autosave(self) -> None:
        """Called with the lock held when a document is added: one background thread for all documents."""
        if self._autosave_thread is None and not self._closing:
            self._autosave_thread = threading.Thread(target=self._autosave_loop, daemon=True, name="autosave")
            self._autosave_thread.start()

    def _autosave_loop(self) -> None:
        while not self._autosave_stop.wait(self.AUTOSAVE_TICK):
            try:
                self._autosave_round()
            except Exception as error:  # nothing here may end the loop: the next round tries again
                log_event(logger, "autosave_round_failed", logging.WARNING, error_code=type(error).__name__)
            try:
                self._trim_round()
            except Exception as error:
                log_event(logger, "trim_round_failed", logging.WARNING, error_code=type(error).__name__)

    def _trim_round(self, now: float | None = None) -> None:
        """Documents whose window has been out of view for a while give their physical memory back. Only this
        product's own editor processes are touched; one that comes back into view is paged in again as it is used."""
        now = time.monotonic() if now is None else now
        due: list[tuple[Slot, int]] = []
        with self._lock:
            for slot in self._slots.values():
                hidden = slot.id != self._active or self._overlay
                if not hidden:
                    slot.hidden_since, slot.trimmed = None, False
                    continue
                if slot.hidden_since is None:
                    slot.hidden_since = now
                pid = slot.session._editor_pid() if slot.session is not None and slot.state == "ready" else None
                if pid is not None and not slot.trimmed and now - slot.hidden_since >= self.TRIM_AFTER_SECONDS:
                    due.append((slot, pid))
        for slot, pid in due:
            count = self._trimmer(pid)
            slot.trimmed = True
            log_event(logger, "editor_memory_returned", logging.DEBUG, processes=count)

    def _autosave_round(self) -> None:
        try:
            interval = self.autosave_seconds()
        except Exception:  # an unreadable settings file never stops the documents
            interval = 0
        if interval <= 0:
            return
        with self._lock:
            due = [
                slot for slot in self._slots.values()
                if slot.state == "ready" and slot.session is not None and self._unsaved(slot)
                and time.monotonic() - slot.autosaved_mono >= interval
            ]
        for slot in due:  # one at a time: the editors are never asked to write together
            if self._autosave_stop.is_set():
                return
            self.snapshot(slot)

    @staticmethod
    def _unsaved(slot: Slot) -> bool:
        return slot.unsaved_recovery or bool(slot.document is not None and slot.document["modified"])

    def snapshot(self, slot: Slot, timeout: float = 30.0) -> bool:
        """Copies the document, as it is now, into the recovery store. The document itself is not saved, not marked
        saved and not moved; its Save destination and the file it was opened from are never written. Returns whether a
        snapshot was made. A failure is logged and never reaches the person."""
        with self._lock:
            session = slot.session
        if session is None or session.agent is None or slot.state != "ready":
            return False
        if not slot.saving.acquire(blocking=False):
            return False  # a Save is under way: it is the better copy
        try:
            agent = _agent_of(session)
            suffix = SUFFIX[session.kind]
            agent.call("store_copy", {"name": "autosave"}, timeout=timeout)
            agent.verify_running()
            stored = session.working / ("autosave" + suffix)
            if validate_document_path(str(stored)) != stored:
                raise AccessError("special_file")
            source = slot.destination.name if slot.destination is not None and slot.origin == "opened" else ""
            self.store().write(slot.id, stored, title=slot.title, origin=slot.origin, source_name=source)
            stored.unlink(missing_ok=True)
            with self._lock:
                slot.autosaved_mono = time.monotonic()
                slot.autosaved_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self._release_recovered(slot)
            log_event(logger, "autosave_written", logging.INFO, kind=slot.kind, origin=slot.origin)
            return True
        except (AgentError, AutosaveError, AccessError, OSError, SessionError, EditorProblem) as error:
            code = getattr(error, "code", type(error).__name__)
            log_event(logger, "autosave_failed", logging.WARNING, error_code=code)
            return False
        finally:
            slot.saving.release()

    def _release_recovered(self, slot: Slot) -> None:
        """The snapshot a document was restored from is removed only once the document has a snapshot or a saved file
        of its own, so there is never a moment when the work exists nowhere else."""
        if slot.recovered_from:
            identifier, slot.recovered_from = slot.recovered_from, ""
            with contextlib.suppress(AutosaveError, OSError):
                self.store().discard(identifier)

    def _forget(self, slot: Slot) -> None:
        """The document was saved or closed on purpose: its snapshot is not recovery data any more."""
        self._release_recovered(slot)
        if self._autosave is not None:
            with contextlib.suppress(OSError):
                self._autosave.forget(slot.id)
        slot.autosaved_at = ""

    def recoverable(self) -> list[Item]:
        return self.store().recoverable()

    def discard_recovery(self, item_id: str) -> None:
        try:
            self.store().discard(item_id)
        except AutosaveError as error:
            raise EditorProblem(error.code, 404) from error

    def restore(self, item_id: str, region: Region) -> str:
        """Opens a snapshot of an earlier session in a new tab, as an UNTITLED document: Save asks for a name, so no
        file is overwritten. The snapshot goes through the same checks as a file the person opens: path rules, a private
        copy, validation in a limited process, macro refusal. A snapshot of a document that came from a user file needs
        opening to be enabled; one of a document made in the application does not."""
        service = self._service
        if service.engine.state != "available" or service.engine.program is None:
            raise EditorRefused("engine_unavailable")
        if not service.network_protection().protected:
            raise EditorRefused("network_protection_missing")
        with self._lock:
            for other in self._slots.values():
                if other.recovered_from == item_id:
                    again = other.id
                    break
            else:
                again = ""
        if again:
            self.activate(again)
            return again
        try:
            item, path = self.store().get(item_id)
        except AutosaveError as error:
            raise EditorProblem(error.code, 404 if error.code == "unknown_recovery" else 409) from error
        if item.origin == "opened" and not service.opening_enabled:
            raise EditorRefused("opening_disabled")
        self._make_room()
        with self._lock:
            if len(self._slots) >= MAX_DOCUMENTS:
                raise EditorRefused("too_many_documents")
            roomy = memory_budget.ledger.room_for(self._document_need(), memory_budget.snapshot())
            if self._slots and not roomy:
                raise EditorRefused("not_enough_memory")
        try:
            session_id = service.workcopies.open(path)
        except SessionRejected as rejected:
            log_event(logger, "recovery_rejected", logging.WARNING, count=len(rejected.result.findings))
            raise DocumentRefused(rejected.result.reasons()) from None
        except WorkcopyError as error:
            raise EditorProblem(error.code, 409) from error
        try:
            # The private copy must be the very bytes the seal vouched for: a file swapped after the check is refused.
            if service.workcopies.copy_sha256(session_id) != item.sha256:
                log_event(logger, "recovery_changed_after_check", logging.WARNING)
                raise EditorProblem("recovery_damaged", 409)
            inventory = service.workcopies.macro_inventory(session_id)
            if inventory["bearing"] or inventory["parts"] or inventory["events"]:
                raise EditorProblem("macros_refused", 422)
            opened = Opened(
                path, service.workcopies.copy_path(session_id), service.workcopies.copy_sha256(session_id), session_id,
            )
            return self.start(KIND_OF_SUFFIX[path.suffix.lower()], region, opened=opened, recovered=item)
        except BaseException:
            with contextlib.suppress(WorkcopyError):
                service.workcopies.discard(session_id, confirm=True)
            raise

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
            if self._closing or self._spare is not None or self._slots:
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

    def start(self, kind: str, region: Region, *, opened: Opened | None = None, recovered: Item | None = None) -> str:
        """Opens a new untitled document, or the validated private copy in `opened`, and makes it the active one.
        Returns its identifier."""
        if kind not in KINDS:
            raise EditorProblem("bad_kind", 400)
        service = self._service
        if service.engine.state != "available" or service.engine.program is None:
            raise EditorRefused("engine_unavailable")
        if not service.network_protection().protected:
            # The same rule as every editor start: not before the network protection is verified.
            raise EditorRefused("network_protection_missing")
        self._make_room()
        with self._lock:
            if self._closing:
                raise EditorRefused("editor_ended")
            for dead in [s for s in self._slots.values() if s.state == "failed" and s.session is None]:
                self._slots.pop(dead.id)  # a failed start was reported; it does not hold a place
                memory_budget.ledger.release(f"editor:{dead.id}")
            if len(self._slots) >= MAX_DOCUMENTS:
                raise EditorRefused("too_many_documents")
            roomy = memory_budget.ledger.room_for(self._document_need(), memory_budget.snapshot())
            if self._slots and self._spare is None and not roomy:
                raise EditorRefused("not_enough_memory")
            previous = self._current()
            spare = self._take_spare()
            session = spare or self._new_session()
            slot = self._add(kind)
            if spare is None:
                memory_budget.ledger.promise(f"editor:{slot.id}", self._document_need())
            slot.session = session
            if opened is not None:
                slot.destination, slot.digest, slot.workcopy = opened.original, opened.sha256, opened.session_id
                slot.origin = "opened"
            if recovered is not None:
                # Untitled and unsaved: Save asks for a name, and closing asks first.
                slot.destination, slot.digest = None, ""
                slot.origin, slot.recovered_from, slot.unsaved_recovery = recovered.origin, recovered.id, True
                slot.title_override = f"Recovered {recovered.title}"[:120]
            self._region, self._overlay = region, False  # the page is showing the new document now
        if previous is not None:
            self._park(previous)
        opener = threading.Thread(
            target=self._open, args=(slot, session, kind, region, opened), daemon=True, name="embedded-open"
        )
        opener.start()
        return slot.id

    def open_file(self, chosen: Path, region: Region) -> str:
        """Opens an existing DOCX, XLSX or PPTX in its own tab, through the full gate: opening must be enabled, the
        network protection verified, the path real and local, the file copied once into a private folder and validated
        in a limited process, macro-bearing files refused. The original is only read. Returns the document id."""
        service = self._service
        if not service.opening_enabled:
            raise EditorRefused("opening_disabled")
        if service.engine.state != "available" or service.engine.program is None:
            raise EditorRefused("engine_unavailable")
        if not service.network_protection().protected:
            raise EditorRefused("network_protection_missing")
        try:
            path = validate_document_path(str(chosen), tuple(OPEN_SUFFIXES))
        except AccessError as error:
            raise EditorProblem(error.code, 404 if error.code == "not_found" else 400) from error
        with self._lock:
            for other in self._slots.values():
                same = other.destination is not None and (
                    os.path.normcase(str(other.destination)) == os.path.normcase(str(path)))
                if same:
                    again = other.id  # one tab per file: opening it twice could only produce two diverging copies
                    break
            else:
                again = ""
        if again:
            self.activate(again)
            return again
        # Admission is decided before anything is copied: a refusal leaves nothing behind.
        self._make_room()
        with self._lock:
            if len(self._slots) >= MAX_DOCUMENTS:
                raise EditorRefused("too_many_documents")
            roomy = memory_budget.ledger.room_for(self._document_need(), memory_budget.snapshot())
            if self._slots and not roomy:
                raise EditorRefused("not_enough_memory")
        try:
            session_id = service.workcopies.open(path)
        except SessionRejected as rejected:
            log_event(logger, "document_rejected", logging.WARNING, count=len(rejected.result.findings))
            raise DocumentRefused(rejected.result.reasons()) from None
        except WorkcopyError as error:
            raise EditorProblem(error.code, 409) from error
        try:
            inventory = service.workcopies.macro_inventory(session_id)
            if inventory["bearing"] or inventory["parts"] or inventory["events"]:
                raise EditorProblem("macros_refused", 422)
            opened = Opened(
                path, service.workcopies.copy_path(session_id), service.workcopies.copy_sha256(session_id), session_id,
            )
            return self.start(KIND_OF_SUFFIX[path.suffix.lower()], region, opened=opened)
        except BaseException:
            with contextlib.suppress(WorkcopyError):
                service.workcopies.discard(session_id, confirm=True)
            raise

    def _drop_workcopy(self, slot: Slot) -> None:
        """Forgets the private working copy of a document that is closed. Called only when its work is saved or the
        person chose to discard it."""
        if slot.workcopy:
            identifier, slot.workcopy = slot.workcopy, ""
            with contextlib.suppress(WorkcopyError, OSError):
                self._service.workcopies.discard(identifier, confirm=True)

    def _document_need(self) -> int:
        """Called with the lock held. Bytes to expect for one more editor, from the largest one running now."""
        largest = 0
        for slot in self._slots.values():
            pid = slot.session._editor_pid() if slot.session is not None else None
            if pid is None:
                continue
            try:
                largest = max(largest, int(psutil.Process(pid).memory_info().private))
            except (psutil.Error, AttributeError, OSError):
                continue
        return min(max(int(largest * OBSERVED_MARGIN), DOCUMENT_FLOOR_BYTES), DOCUMENT_CEILING_BYTES)

    MAKE_ROOM_SECONDS = 3.0

    def _make_room(self) -> None:
        """Before one more document is admitted: if it would not fit, the memory held by the documents that are already
        open is given back first (the one shown now is about to be put out of view), and the question is asked again for
        a few seconds while Windows takes the pages. Nothing is closed or saved; only this product's own editors are
        touched. If it still does not fit, the caller refuses with the usual explanation."""
        with self._lock:
            if not self._slots:
                return
            need = self._document_need()
            pids = [slot.session._editor_pid() for slot in self._slots.values() if slot.session is not None]
        if memory_budget.ledger.room_for(need, memory_budget.snapshot()):
            return
        for pid in pids:
            if pid is not None:
                self._trimmer(pid)
        end = time.monotonic() + self.MAKE_ROOM_SECONDS
        while time.monotonic() < end:
            time.sleep(0.25)
            if memory_budget.ledger.room_for(need, memory_budget.snapshot()):
                log_event(logger, "room_made_by_giving_memory_back", logging.INFO)
                return

    @staticmethod
    def _park(slot: Slot) -> None:
        """Hides a document's window. Nothing is closed, saved or discarded."""
        session = slot.session
        if session is not None and session.host is not None:
            session.host.set_overlay_open(True)

    def _unpark(self, slot: Slot) -> None:
        session = slot.session
        if session is None or session.host is None:
            return
        if self._region is not None:
            session.set_region(self._region)
        session.host.set_overlay_open(self._overlay)

    def _open(self, slot: Slot, session: EmbeddedSession, kind: str, region: Region, opened: Opened | None) -> None:
        def load(target: EmbeddedSession) -> Any:
            if opened is None:
                return target.open_untitled(kind, region)
            return target.open_untitled(kind, region, existing=opened.copy, expected_sha256=opened.sha256)

        try:
            try:
                timings = load(session)
            except SessionError as error:
                if error.code != "editor_ended":
                    raise
                # The spare had died while it waited. One cold start instead.
                session.close()
                fresh = self._new_session()
                with self._lock:
                    if slot.session is not session:
                        return
                    slot.session = session = fresh
                timings = load(session)
        except SessionError as error:
            with self._lock:
                if slot.session is session:
                    slot.session, slot.state, slot.reason = None, "failed", error.code
                memory_budget.ledger.release(f"editor:{slot.id}")
            self._drop_workcopy(slot)
            return
        with self._lock:
            if slot.session is not session:  # closed while it was opening
                session.close()
                return
            slot.state = "ready"
            # Its memory is in the measured free memory now: it is no longer promised on top of that.
            memory_budget.ledger.release(f"editor:{slot.id}")
            slot.timings = {
                "total": timings.shown, "editor": timings.editor_started, "agent": timings.agent_ready,
                "document": timings.document_created, "placed": timings.placed,
            }
            parked = self._active != slot.id
            log_event(
                logger, "editor_ready", logging.INFO, kind=slot.kind, duration_ms=round(timings.shown),
                editor_ms=round(timings.editor_started), agent_ms=round(timings.agent_ready),
                document_ms=round(timings.document_created), placed_ms=round(timings.placed),
                documents=len(self._slots),
            )
            slot.poller = threading.Thread(
                target=self._poll, args=(session, slot.stop), daemon=True, name="embedded-poll"
            )
            slot.poller.start()
        if parked and session.host is not None:
            session.host.set_overlay_open(True)  # the person switched away while it was still opening

    def _slot_of(self, session: EmbeddedSession) -> Slot | None:
        for slot in self._slots.values():
            if slot.session is session:
                return slot
        return None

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
                    slot = self._slot_of(session)
                    if slot is None or stop.is_set():
                        return
                    slot.state, slot.reason, slot.document = "failed", "editor_not_isolated", None
                    slot.session = None
                    stop.set()
                session.stop_untrusted()
                return
            try:
                document = agent.call("state", timeout=POLL_TIMEOUT)
            except AgentError:
                document = None  # unknown, which counts as unsaved
            with self._lock:
                slot = self._slot_of(session)
                if slot is None or stop.is_set():
                    return
                slot.document = document

    def status(self) -> dict[str, Any]:
        with self._lock:
            slot = self._current()
            tabs = [
                {
                    "id": other.id, "kind": other.kind, "title": other.title, "state": other.state,
                    "modified": True if other.unsaved_recovery else (
                        None if other.document is None else bool(other.document["modified"])),
                    "autosaved_at": other.autosaved_at,
                }
                for other in self._slots.values()
            ]
            active = slot.id if slot is not None else ""
            session = slot.session if slot is not None else None
            state = slot.state if slot is not None else "none"
            reason = slot.reason if slot is not None else ""
            document = slot.document if slot is not None else None
        result: dict[str, Any] = {
            "state": state, "reason": reason, "kind": slot.kind if slot is not None else "",
            "timings": dict(slot.timings) if slot is not None else {},
            "title": slot.title if slot is not None else "Untitled",
            "modified": True if (slot is not None and slot.unsaved_recovery) else (
                None if document is None else bool(document["modified"])),
            "active": active, "documents": tabs,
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

    def activate(self, identifier: str) -> None:
        """Shows another open document. The one that was shown is parked, not closed, and nothing is saved."""
        with self._lock:
            target = self._slots.get(identifier)
            if target is None:
                raise EditorProblem("no_such_document", 404)
            if self._active == identifier:
                return
            previous = self._current()
            self._active = identifier
        if previous is not None:
            self._park(previous)
        self._unpark(target)

    # --- what the page may ask ---------------------------------------------------------------------------------

    def _ready(self) -> tuple[Slot, EmbeddedSession]:
        with self._lock:
            slot = self._current()
            session = None if slot is None else slot.session
            if slot is None or session is None or slot.state != "ready" or session.agent is None:
                raise EditorProblem("no_document", 409)
            return slot, session

    def set_region(self, region: Region) -> None:
        with self._lock:
            self._region = region
            session = self._session
        if session is not None:
            session.set_region(region)

    def set_overlay(self, overlay_open: bool) -> None:
        with self._lock:
            self._overlay = bool(overlay_open)
            session = self._session
        if session is not None and session.host is not None:
            session.host.set_overlay_open(overlay_open)

    def command(self, name: str, arguments: dict[str, Any]) -> None:
        if name not in COMMANDS:
            raise EditorProblem("unknown_command", 400)
        _, session = self._ready()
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
        slot, session = self._ready()
        agent = _agent_of(session)
        suffix = SUFFIX[session.kind]
        if not slot.saving.acquire(blocking=False):
            raise EditorProblem("save_in_progress", 409)
        try:
            with self._lock:
                target, known = slot.destination, slot.digest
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
            stored = session.working / ("document" + suffix)
            if slot.workcopy and not validate_isolated(stored, session.folder, allow_macros=False).accepted:
                # What the editor wrote is checked like what it was given: an unsafe result is not put in place.
                raise EditorProblem("save_refused", 422)
            digest = self._publish(stored, target,
                                   expected=None if new_destination else known)
            with self._lock:
                slot.destination, slot.digest = target, digest
                slot.document = None
                slot.unsaved_recovery, slot.title_override = False, ""
            agent.call("mark_saved", timeout=5.0)
            self._forget(slot)
            self._register_recent(target)
            return "saved"
        except AccessError as error:
            raise EditorProblem(error.code, 409 if error.code == "target_exists" else 400) from error
        except AgentError as error:
            raise self._problem(error) from error
        except OSError as error:
            raise EditorProblem("write_failed", 500) from error
        finally:
            slot.saving.release()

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
        _, session = self._ready()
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

    def close(self, discard: bool, identifier: str | None = None) -> None:
        """Closes a document (the active one unless `identifier` names another). With unsaved changes it refuses unless
        `discard` (the page asks the person first). Closing never touches another document."""
        with self._lock:
            slot = self._slots.get(identifier) if identifier else self._current()
            if slot is None:
                return
            session, document = slot.session, slot.document
        if session is None:  # a failed start: nothing to save
            with self._lock:
                self._remove(slot)
            return
        if not discard and document is None and session.agent is not None:
            # The poller has not reported yet (a document closed right after opening): ask once, with a short bound.
            # An editor that does not answer stays "unknown", which is treated as unsaved.
            try:
                document = session.agent.call("state", timeout=2.0)
            except AgentError:
                document = None
        with self._lock:
            if slot.session is not session:
                return
            if not discard and (document is None or document["modified"] or slot.unsaved_recovery):
                raise EditorProblem("unsaved_changes", 409)
            slot.session = None
            slot.stop.set()
            successor = self._remove(slot)
        session.close()
        self._drop_workcopy(slot)
        self._forget(slot)
        if successor is not None:
            self._unpark(successor)

    def _remove(self, slot: Slot) -> Slot | None:
        """Called with the lock held. Forgets the document. If it was the shown one, the neighbour to its left (else
        to its right) is shown next; that one is returned so the caller can place it."""
        order = list(self._slots)
        index = order.index(slot.id)
        self._slots.pop(slot.id, None)
        memory_budget.ledger.release(f"editor:{slot.id}")
        if self._active != slot.id:
            return None
        remaining = list(self._slots)
        self._active = remaining[min(max(index - 1, 0), len(remaining) - 1)] if remaining else None
        return self._current()

    def shutdown(self) -> None:
        # A last snapshot of every document with unsaved work, bounded in time, before the editors are ended.
        self._autosave_stop.set()
        with self._lock:
            pending = [slot for slot in self._slots.values() if slot.state == "ready" and self._unsaved(slot)]
        kept: set[str] = set()
        for slot in pending:
            if self.snapshot(slot, timeout=self.SHUTDOWN_SNAPSHOT_SECONDS) or slot.autosaved_at:
                kept.add(slot.id)
        with self._lock:
            # A document whose state is unknown keeps whatever snapshot it has: unsaved work is never dropped here.
            kept |= {slot.id for slot in self._slots.values() if slot.document is None and slot.autosaved_at}
            self._closing = True
            spare = self._take_spare()
            sessions = []
            for slot in self._slots.values():
                slot.stop.set()
                if slot.session is not None:
                    sessions.append(slot.session)
                slot.session, slot.state = None, "none"
            self._slots.clear()
            self._active = None
        if spare is not None:
            spare.close()
        for session in sessions:
            session.close()
        # The private working copies stay on disk on purpose: they are the recovery data of documents that were open.
        if self._autosave is not None:
            with contextlib.suppress(OSError):
                self._autosave.close_session(kept)
