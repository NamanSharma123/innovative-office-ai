"""Lifecycle of the authenticated loopback server (SR-01, SR-04, SR-20; review findings F1, F2, F5, F6, F7)."""

import http.client
import json
import logging
import socket
import sys
import threading
import time
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from django.conf import settings
from django.core.wsgi import get_wsgi_application
from waitress import wasyncore
from waitress.server import create_server

from core import metrics, offline, runtime, ui_assets
from core.logging_config import BoundedFileHandler, configure_logging, log_event, shutdown_logging
from core.private_dirs import PrivateDirectoryError, ensure_private_directory
from ioai_launcher.storage import InstanceRunning, Storage
from jobs.database import StorageError

logger = logging.getLogger("ioai.launcher")

HOST = "127.0.0.1"
MAX_BODY_BYTES = 1024 * 1024
WAITRESS_OPTIONS: dict[str, Any] = {
    # Empty identity removes the Server header.
    "ident": "",
    "threads": 4,
    "connection_limit": 64,
    "backlog": 64,
    "channel_timeout": 30,
    "cleanup_interval": 10,
    "asyncore_loop_timeout": 1,
    "max_request_header_size": 16 * 1024,
    "max_request_body_size": MAX_BODY_BYTES,
    # Above the body limit, so request bodies are never spooled to temporary files.
    "inbuf_overflow": 2 * MAX_BODY_BYTES,
    # Above the largest response held in memory (the UI bundle cap), so responses are not spooled to the
    # system temporary folder (review G4). Larger future outputs need the private folder from SR-21.
    "outbuf_overflow": 17 * 1024 * 1024,
    "expose_tracebacks": False,
}


class StartupError(RuntimeError):
    """Carries only a fixed code that is safe to show and log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def bind_loopback_socket() -> socket.socket:
    """An ephemeral loopback port that other processes cannot also bind."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            # Waitress later requests SO_REUSEADDR; Windows refuses it on an exclusive socket.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((HOST, 0))
        listener.setblocking(False)
    except OSError:
        listener.close()
        raise
    return listener


class LocalServer:
    """Use once: start(), then stop(). Only one instance may be active in a process."""

    _active = threading.Lock()

    def __init__(
        self,
        data_directory: Path,
        ready_timeout: float = 15.0,
        ui_directory: Path | None = None,
        logs_directory: Path | None = None,
    ) -> None:
        self.data_directory = data_directory
        self.logs_directory = logs_directory
        self.ui_directory = ui_directory
        self.ui_file_count = 0
        self.ready_timeout = ready_timeout
        self.session: runtime.Session | None = None
        self.startup_seconds: float | None = None
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._log_handler: BoundedFileHandler | None = None
        self._socket: socket.socket | None = None
        self._holds_lock = False
        self._used = False
        self.storage: Storage | None = None

    def start(self) -> runtime.Session:
        if self._used or not LocalServer._active.acquire(blocking=False):
            raise StartupError("already_running")
        self._used = self._holds_lock = True
        started = time.perf_counter_ns()
        try:
            session = self._start()
            self._wait_until_ready(session)
        except StartupError as error:
            log_event(logger, "startup_failed", logging.ERROR, error_code=error.code)
            self.stop()
            raise
        except BaseException as error:
            log_event(logger, "startup_failed", logging.ERROR, exc_info=True, error_code="unexpected")
            self.stop()
            if isinstance(error, Exception):
                raise StartupError("unexpected") from error
            raise
        self.startup_seconds = (time.perf_counter_ns() - started) / 1e9
        metrics.STARTUP_DURATION.set(self.startup_seconds)
        log_event(logger, "server_ready", port=session.port, duration_ms=self.startup_seconds * 1000)
        return session

    def _start(self) -> runtime.Session:
        from ioai_launcher.local_volume import local_volume

        if settings.DEBUG:
            raise StartupError("debug_enabled")
        try:
            for target in (self.data_directory, self.data_directory / "db",
                           self.logs_directory or self.data_directory / "logs"):
                if not local_volume(target):
                    raise StartupError("data_directory_unavailable")
            self.data_directory.mkdir(parents=True, exist_ok=True)
            logs = ensure_private_directory(
                self.logs_directory or self.data_directory / "logs", check_contents=True
            )
            self._log_handler = configure_logging(logs)
        except PrivateDirectoryError as error:
            raise StartupError("private_storage_unavailable") from error
        except OSError as error:
            raise StartupError("data_directory_unavailable") from error
        settings.IOAI_DATA_DIR = str(self.data_directory)
        offline.load_trusted_keys(offline.application_folder())
        self.storage = Storage(self.data_directory)
        try:
            self.storage.open()
        except InstanceRunning as error:
            raise StartupError("already_running") from error
        except PrivateDirectoryError as error:
            raise StartupError("private_storage_unavailable") from error
        except StorageError as error:
            # A fixed code; a damaged or newer database is left as it is.
            raise StartupError(str(error)) from error
        except OSError as error:
            raise StartupError("data_directory_unavailable") from error
        if self.ui_directory is not None:
            try:
                bundle = ui_assets.load_bundle(self.ui_directory)
            except ui_assets.UiBundleError as error:
                raise StartupError("ui_unavailable") from error
            ui_assets.activate(bundle)
            self.ui_file_count = len(bundle)
        try:
            self._socket = bind_loopback_socket()
        except OSError as error:
            raise StartupError("bind_failed") from error
        session = runtime.Session(port=self._socket.getsockname()[1], token=runtime.new_token())
        application = get_wsgi_application()
        # django.setup() above must not leave Django's default log handlers in place.
        self._server = create_server(application, sockets=[self._socket], **WAITRESS_OPTIONS)
        # Credentials exist before the first request can be served.
        runtime.configure(session)
        self.session = session
        self._thread = threading.Thread(target=self._server.run, name="ioai-http", daemon=True)
        self._thread.start()
        return session

    def _wait_until_ready(self, session: runtime.Session) -> None:
        deadline = time.monotonic() + self.ready_timeout
        delay = 0.01
        while time.monotonic() < deadline:
            if self._thread is None or not self._thread.is_alive():
                raise StartupError("server_stopped")
            if self._probe(session):
                return
            time.sleep(delay)
            delay = min(delay * 2, 0.25)
        raise StartupError("not_ready")

    def _probe(self, session: runtime.Session) -> bool:
        # http.client never uses proxy settings.
        connection = http.client.HTTPConnection(HOST, session.port, timeout=2)
        try:
            connection.request("GET", "/api/v1/health/", headers={"Authorization": f"Bearer {session.token}"})
            response = connection.getresponse()
            return response.status == 200 and json.loads(response.read()).get("status") == "ok"
        except (OSError, http.client.HTTPException, ValueError):
            return False
        finally:
            connection.close()

    def stop(self, timeout: float = 10.0) -> bool:
        """Idempotent. Returns False if the server thread did not finish within the timeout."""
        clean = True
        # Revoke the credential first: requests still in flight are refused from here on.
        if self._holds_lock:
            runtime.configure(None)
            ui_assets.activate(None)
        server, thread = self._server, self._thread
        self._server = self._thread = None
        if server is not None:
            if thread is not None and thread.is_alive():
                # Sockets are closed by the loop thread itself; asyncore is not thread-safe.
                try:
                    server.trigger.pull_trigger(lambda: wasyncore.close_all(server._map))
                except OSError:
                    # The wake-up socket is unusable (seen once as WinError 10038). Close from here instead, and
                    # finish the shutdown: an exception here would keep the instance lock and storage open.
                    log_event(logger, "server_wake_failed", logging.WARNING)
                    wasyncore.close_all(server._map, ignore_all=True)
                thread.join(timeout)
                clean = not thread.is_alive()
            else:
                wasyncore.close_all(server._map)
            clean = bool(server.task_dispatcher.shutdown(cancel_pending=True, timeout=timeout)) and clean
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        self.session = None
        if self.storage is not None:
            clean = self.storage.close(timeout) and clean
            self.storage = None
        if self._log_handler is not None:
            log_event(logger, "server_stopped", logging.INFO if clean else logging.ERROR)
            shutdown_logging(self._log_handler)
            self._log_handler = None
        if self._holds_lock and clean:
            self._holds_lock = False
            LocalServer._active.release()
        return clean

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.stop()
