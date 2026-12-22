"""One document edited inside the application window (ADR 0009).

A session owns one restricted editor (one process, one private working folder: per-document isolation is not
weakened), the channel to its agent and its host. An editor may be started ahead of time (`prepare`) and used later
for exactly one document. The document is created in the editor, hidden; the host places the window over
the editing area; only then is it shown. Nothing is saved before the person asks: the working folder is private and
holds nothing until the first Save.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.private_dirs import ensure_private_directory
from engine.detect import Engine
from engine.editor import launch_embedded_editor
from engine.embed.agent import AgentError, EditorAgent
from engine.embed.host import EditorHost, HostState, HostStatus, Region
from jobs.registry import JobFailed

logger = logging.getLogger(__name__)
PLACE_TIMEOUT_SECONDS = 15.0
KINDS = ("writer", "sheets", "slides")


@dataclass
class Timings:
    """Milliseconds from the call, per step. Measured, never assumed."""

    editor_started: float = 0.0
    agent_ready: float = 0.0
    document_created: float = 0.0
    placed: float = 0.0
    shown: float = 0.0
    values: dict[str, float] = field(default_factory=dict)


class SessionError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EmbeddedSession:
    def __init__(
        self, engine: Engine, profiles_root: Path, untitled_root: Path, shell_handle: Callable[[], int | None],
        make_host: Callable[[Callable[[], int | None]], EditorHost],
    ) -> None:
        self.engine, self.profiles_root, self.untitled_root = engine, profiles_root, untitled_root
        self._shell_handle, self._make_host = shell_handle, make_host
        self.identifier = "session-" + secrets.token_hex(16)
        self.kind = ""
        self.folder = untitled_root / self.identifier
        self.editor: Any = None
        self.agent: EditorAgent | None = None
        self.host: EditorHost | None = None
        self.timings = Timings()
        self.shown_at: float | None = None
        self._lock = threading.Lock()
        self._preparing = threading.Lock()
        self._closed = False

    @property
    def working(self) -> Path:
        return self.folder / "working"

    def _editor_pid(self) -> int | None:
        editor = self.editor
        return int(editor.pid) if editor is not None and editor.poll() is None else None

    def prepare(self) -> None:
        """Starts the editor, without a document, and waits until it answers and is isolated. Does nothing if that was
        already done, and waits for a preparation that is under way. Raises SessionError; on failure nothing is left
        running."""
        with self._preparing:
            self._prepare()

    def _prepare(self) -> None:
        if self._closed:
            raise SessionError("editor_ended")
        if self.alive():
            return
        if self.agent is not None:
            raise SessionError("editor_ended")
        began = time.monotonic()
        try:
            # Shutdown can race background preparation. Never publish a process after close has returned.
            with self._lock:
                if self._closed:
                    raise SessionError("editor_ended")
                ensure_private_directory(self.untitled_root)
                ensure_private_directory(self.folder)
                ensure_private_directory(self.working)
                editor, agent = launch_embedded_editor(self.engine, self.profiles_root, self.working)
                self.editor, self.agent = editor, agent
            self.timings.editor_started = round((time.monotonic() - began) * 1000, 1)
            agent.wait_ready(lambda: True if editor.poll() is None else None)
        except (AgentError, JobFailed, OSError) as error:
            self.close()
            raise SessionError(getattr(error, "code", "editor_not_started")) from error

    def alive(self) -> bool:
        return self.agent is not None and self._editor_pid() is not None

    def open_untitled(self, kind: str, region: Region | None = None, *, existing: Path | None = None,
                      expected_sha256: str = "") -> Timings:
        """New document, or with `existing` a private copy that the application already validated, shown inside the
        window. Raises SessionError; on any failure nothing is left running."""
        if kind not in KINDS:
            raise SessionError("bad_kind")
        began = time.monotonic()
        self.kind = kind

        def since() -> float:
            return round((time.monotonic() - began) * 1000, 1)

        self.prepare()
        self.timings.agent_ready = since()
        try:
            agent = self.agent
            if agent is None:
                raise SessionError("editor_ended")
            if existing is None:
                agent.call("new", {"kind": kind}, timeout=60)
            else:
                name = "opened" + existing.suffix.lower()
                destination = self.working / name
                digest = hashlib.sha256()
                with existing.open("rb") as source, destination.open("xb") as target:
                    while chunk := source.read(1 << 20):
                        digest.update(chunk)
                        target.write(chunk)
                if expected_sha256 and digest.hexdigest() != expected_sha256:
                    raise SessionError("copy_changed")  # the bytes that were checked are the bytes that are opened
                if agent.call("open", {"name": name}, timeout=120) != kind:
                    raise SessionError("input_did_not_open")
            self.timings.document_created = since()
            handle = agent.call("window")
            with self._lock:
                if self._closed:
                    raise SessionError("editor_ended")
                self.host = self._make_host(self._editor_pid)
                if isinstance(handle, int) and handle > 0:
                    self.host.expect_window(handle)
                if region is not None:
                    self.host.set_region(region)
                self.host.start()
            self._wait_placed(began)
            self.timings.placed = since()
            self.shown_at = time.monotonic()
            agent.call("show")
            self._wait_state(HostState.READY, 15.0)
            self.timings.shown = since()
        except (AgentError, JobFailed, OSError) as error:
            self.close()
            raise SessionError(getattr(error, "code", "editor_not_started")) from error
        except SessionError:
            self.close()
            raise
        return self.timings

    def set_region(self, region: Region) -> None:
        if self.host is not None:
            self.host.set_region(region)

    def _wait_placed(self, began: float) -> None:
        deadline = time.monotonic() + PLACE_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            status = self.host.status() if self.host is not None else HostStatus(HostState.FAILED)
            if status.placed:
                return
            if status.state in (HostState.FAILED, HostState.CLOSED):
                raise SessionError(status.reason or "editor_window_not_found")
            time.sleep(0.005)
        raise SessionError("editor_not_placed")

    def _wait_state(self, state: HostState, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.host is not None and self.host.status().state is state:
                return
            time.sleep(0.005)
        raise SessionError("editor_not_shown")

    def status(self) -> HostStatus:
        return self.host.status() if self.host is not None else HostStatus(HostState.CLOSED, "not_started")

    def stop_untrusted(self) -> None:
        """Stop only the owned restricted process. Never issue further agent commands or delete recovery data."""
        with self._lock:
            self._closed = True
            agent, host, editor = self.agent, self.host, self.editor
            self.agent = self.host = self.editor = None
        try:
            if editor is not None:
                editor.terminate()
        finally:
            if agent is not None:
                agent.close()
            if host is not None:
                host.stop()

    def close(self, discard: bool = True) -> None:
        """Ends the host, the editor and its channel, and removes the private folder if `discard`."""
        with self._lock:
            self._closed = True
            agent, host, editor = self.agent, self.host, self.editor
            self.agent = self.host = self.editor = None
        if host is not None:
            host.stop()
        if agent is not None:
            try:
                agent.call("shutdown", timeout=3)
            except AgentError:
                logger.info("editor_shutdown_without_answer")
        if editor is not None:
            self._end_editor(editor)
        if agent is not None:
            agent.close()
        if discard:
            shutil.rmtree(self.folder, ignore_errors=True)

    @staticmethod
    def _end_editor(editor: Any) -> None:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and editor.poll() is None:
            time.sleep(0.05)
        if editor.poll() is None:
            editor.terminate()
