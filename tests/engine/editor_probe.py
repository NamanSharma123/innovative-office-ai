"""TEST HELPERS: observe the visible LibreOffice editor and a loopback endpoint. Synthetic files only."""

import ctypes
import http.server
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import psutil


def processes_under(folder: Path) -> list[psutil.Process]:
    """LibreOffice processes whose profile is `folder` or lies below it, with their children."""
    needle = folder.as_uri().lower()
    found: dict[int, psutil.Process] = {}
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            found[process.pid] = process
            try:
                found.update({child.pid: child for child in process.children(recursive=True)})
            except psutil.Error:
                continue
    return list(found.values())


def window_titles(folder: Path) -> list[str]:
    ids = {process.pid for process in processes_under(folder)}
    user32 = ctypes.windll.user32
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value in ids and user32.IsWindowVisible(wintypes.HWND(handle)):
            text = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(wintypes.HWND(handle), text, 512)
            titles.append(text.value)
        return True

    user32.EnumWindows(visit, 0)
    return titles


def wait_for_window(folder: Path, text: str, seconds: float = 60) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if any(text in title for title in window_titles(folder)):
            return True
        time.sleep(0.2)
    return False


def stop_all(folder: Path) -> None:
    """Test cleanup only: the product never ends the user's editor."""
    processes = processes_under(folder)
    for process in processes:
        try:
            process.kill()
        except psutil.Error:
            continue
    psutil.wait_procs(processes, timeout=20)


class Endpoint:
    """A loopback HTTP server that records what asks for what."""

    def __init__(self) -> None:
        requests: list[dict[str, Any]] = []
        self.requests = requests

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - required name
                requests.append(
                    {"method": self.command, "path": self.path, "agent": self.headers.get("User-Agent", "")}
                )
                self.send_response(404)
                self.end_headers()

            do_HEAD = do_OPTIONS = do_PROPFIND = do_GET  # noqa: N815

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
