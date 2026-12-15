"""The application's side of the editor broker (ADR 0009).

The broker (`engine/editor_broker.py`, under LibreOffice's Python) is started in a limited job and spoken to over its
own standard input and output, which no other process can open. Every call has a deadline. A call that does not
come back in time ends the broker (never the editor, never the application) and reports `timeout`; the document is
still in the editor and a new broker can attach to the same pipe.
"""

from __future__ import annotations

import contextlib
import json
import queue
import threading
import time
from pathlib import Path
from typing import Any

from engine.detect import Engine

BROKER_SCRIPT = Path(__file__).resolve().parent.parent / "editor_broker.py"
BROKER_MEMORY_LIMIT = 512 * 1024 * 1024
# LibreOffice's python.exe needs two processes (measured 2026-12-15: it ends at once with a limit of one).
BROKER_PROCESS_LIMIT = 2
CONNECT_TIMEOUT = 100.0
DEFAULT_TIMEOUT = 15.0
MAX_REPLY_BYTES = 64 * 1024


class BrokerError(Exception):
    """A fixed error code from the broker or from the transport (`timeout`, `broker_ended`)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EditorBroker:
    def __init__(self, engine: Engine, pipe: str, root: Path) -> None:
        self._engine, self._pipe, self._root = engine, pipe, root
        self._process: Any = None
        self._reader: threading.Thread | None = None
        self._group: Any = None
        self._replies: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        self._events: list[dict[str, Any]] = []
        self._calls = threading.Lock()
        self._counter = 0
        self.broken = False

    def start(self, timeout: float = CONNECT_TIMEOUT) -> None:
        from ioai_launcher.process_group import ProcessGroup
        from jobs.process_runner import clean_environment

        if self._engine.python is None:
            raise BrokerError("engine_unavailable")
        command = [str(self._engine.python), "-s", "-P", "-B", str(BROKER_SCRIPT)]
        self._group = ProcessGroup(memory_limit_bytes=BROKER_MEMORY_LIMIT, process_limit=BROKER_PROCESS_LIMIT)
        self._process = self._group.spawn(
            command, stdin=-1, stdout=-1, stderr=-3, cwd=str(self._root), env=clean_environment(self._root)
        )
        self._reader = threading.Thread(target=self._read, daemon=True, name="editor-broker-reader")
        self._reader.start()
        # The pipe name goes over the private standard input, never on a command line other processes can list.
        self._write({"pipe": self._pipe, "root": str(self._root)})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for event in list(self._events):
                if event.get("event") == "connected":
                    return
                if event.get("event") == "failed":
                    self.close()
                    raise BrokerError(str(event.get("error", "engine_error")))
            if self._process.poll() is not None:
                self.close()
                raise BrokerError("broker_ended")
            time.sleep(0.02)
        self.close()
        raise BrokerError("timeout")

    def _write(self, message: dict[str, Any]) -> None:
        try:
            self._process.stdin.write((json.dumps(message) + "\n").encode())
            self._process.stdin.flush()
        except (OSError, ValueError) as error:
            raise BrokerError("broker_ended") from error

    def _read(self) -> None:
        stream = self._process.stdout
        for raw in iter(lambda: stream.readline(MAX_REPLY_BYTES), b""):
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "event" in message:
                self._events.append(message)
                del self._events[:-32]
            else:
                with contextlib.suppress(queue.Full):
                    self._replies.put_nowait(message)

    def call(self, command: str, params: dict[str, Any] | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
        if self.broken or self._process is None:
            raise BrokerError("broker_ended")
        deadline = time.monotonic() + timeout
        if not self._calls.acquire(timeout=timeout):
            raise BrokerError("timeout")
        try:
            self._counter += 1
            identifier = self._counter
            while not self._replies.empty():  # a late answer to an earlier call that timed out
                self._replies.get_nowait()
            self._write({"id": identifier, "cmd": command, "params": params or {}})
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.close()
                    raise BrokerError("timeout")
                try:
                    reply = self._replies.get(timeout=min(remaining, 0.2))
                except queue.Empty:
                    if self._process.poll() is not None:
                        self.close()
                        raise BrokerError("broker_ended") from None
                    continue
                if reply.get("id") != identifier:
                    continue
                if "error" in reply:
                    raise BrokerError(str(reply["error"]))
                return reply.get("ok")
        finally:
            self._calls.release()

    def close(self) -> None:
        """Ends the broker's job. The editor and its document are not touched."""
        self.broken = True
        group, self._group = self._group, None
        if group is not None:
            with contextlib.suppress(Exception):
                group.close()
        process, reader = self._process, self._reader
        if process is not None:
            # The job has ended the broker, so the reader sees the end of the stream and stops; then the handles go.
            if reader is not None and reader is not threading.current_thread():
                reader.join(timeout=2.0)
            for stream in (process.stdin, process.stdout):
                with contextlib.suppress(Exception):
                    stream.close()
