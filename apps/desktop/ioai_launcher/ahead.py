"""Reads the files of Microsoft's WebView2 runtime into the system's file cache while the window is made.

After the computer was switched on, the window is there long before its page: Windows then reads the browser's large
library in small pieces, when they are needed. Reading it once from start to end should be quicker. Begun together with
the application's own files it took from their time what it saved later, so it begins after them. Nothing is run,
changed or kept, and nothing depends on it.
"""

import logging
import sys
import threading
import time
from pathlib import Path

from core.logging_config import log_event

logger = logging.getLogger("ioai.launcher")
# The Evergreen runtime, as Microsoft documents it. `pv` is its version, `location` the folder of the versions.
CLIENT = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
# What every start of the runtime opens, largest first.
NAMES = ("msedge.dll", "msedgewebview2.exe", "icudtl.dat", "resources.pak", "v8_context_snapshot.bin",
         "msedge_100_percent.pak", "msedge_200_percent.pak", "msedge_elf.dll", "Locales/en-US.pak", "libGLESv2.dll",
         "libEGL.dll", "EBWebView/x64/EmbeddedBrowserWebView.dll")
PIECE = 4 * 1024 * 1024
ENOUGH_FREE = 1536 * 1024 * 1024  # with less free memory the files would push out something else
_begun = threading.Lock()
done: tuple[int, float] | None = None  # bytes and milliseconds, for the checks


def runtime() -> Path | None:
    """The folder of the installed runtime, or None."""
    if sys.platform != "win32":
        return None
    import winreg

    for root, place in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{CLIENT}"),
                        (winreg.HKEY_CURRENT_USER, rf"Software\{CLIENT}")):
        try:
            with winreg.OpenKey(root, place) as key:
                folder = Path(str(winreg.QueryValueEx(key, "location")[0])) / str(winreg.QueryValueEx(key, "pv")[0])
        except OSError:
            continue
        if folder.is_dir():
            return folder
    return None


def read(folder: Path) -> int:
    """How many bytes were read. A missing file is left out."""
    total, piece = 0, bytearray(PIECE)
    for name in NAMES:
        try:
            with (folder / name).open("rb", buffering=0) as handle:
                while count := handle.readinto(piece):
                    total += count
        except OSError:
            continue
    return total


def _work() -> None:
    global done
    begun = time.perf_counter_ns()
    try:
        import psutil

        folder = runtime()
        if folder is None or psutil.virtual_memory().available < ENOUGH_FREE:
            return
        total = read(folder)
    except Exception:
        log_event(logger, "read_ahead_failed", logging.WARNING)
        return
    done = total, (time.perf_counter_ns() - begun) / 1e6
    log_event(logger, "read_ahead", duration_ms=done[1], count=total // 1024**2)


def begin() -> None:
    """Once per launch, on Windows only."""
    if sys.platform == "win32" and _begun.acquire(blocking=False):
        threading.Thread(target=_work, name="ioai-read-ahead", daemon=True).start()
