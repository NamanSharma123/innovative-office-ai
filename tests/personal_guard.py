"""Test-only tripwire: Python code in a test process must never touch the user's personal folders.

Added after a save-dialog test wrote a blank Untitled.docx into the real Documents folder (2026-11-27).
It sees file operations of the Python process it is installed in. It cannot see other programs (the Windows
file dialog, LibreOffice, WebView2), so dialog tests also keep a temporary default folder and refuse to type
paths outside it (tests/native/desktop_harness.py).
"""

import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

PERSONAL_NAMES = ("Documents", "Downloads", "Desktop", "Pictures", "Videos", "Music")
# Windows known-folder IDs: the real locations, also when moved to another drive or into OneDrive.
_KNOWN_FOLDERS = (
    "FDD39AD0-238F-46AF-ADB4-6C85480369C7",  # Documents
    "374DE290-123F-4565-9164-39C4925E467B",  # Downloads
    "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",  # Desktop
    "33E28130-4E1E-4676-835A-98395C3BC3BB",  # Pictures
    "18989B1D-99B5-455B-841C-AB7C74E4DDFC",  # Videos
    "4BD8D571-6D19-48D3-BE97-422220080E43",  # Music
)
_PROCESS_EVENTS = {"subprocess.Popen", "os.startfile", "os.startfile/2", "os.system"}
_EVENTS = {
    "os.link",
    "os.symlink",
    "open", "os.chmod", "os.listdir", "os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.scandir",
    "os.truncate", "os.utime", "shutil.copyfile", "shutil.copytree", "shutil.move", "shutil.rmtree",
    "sqlite3.connect", "tempfile.mkstemp", "tempfile.mkdtemp",
}


class PersonalFolderAccess(RuntimeError):
    pass


def _normalise(value: Any) -> str:
    """Text form only: no filesystem access."""
    text = os.fsdecode(value)
    if text.startswith("\\\\?\\"):
        text = text[4:]
    return os.path.normcase(os.path.abspath(text))  # noqa: PTH100


def known_folder_paths() -> list[str]:
    """Asks Windows where the folders are. It reads the setting, not the folders."""
    if sys.platform != "win32":
        return []
    import ctypes
    import uuid
    from ctypes import wintypes

    found = []
    shell32 = ctypes.WinDLL("shell32")
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.c_char_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)
    ]
    for identifier in _KNOWN_FOLDERS:
        result = ctypes.c_wchar_p()
        # KF_FLAG_DONT_VERIFY: do not touch the folder.
        if shell32.SHGetKnownFolderPath(uuid.UUID(identifier).bytes_le, 0x4000, None, ctypes.byref(result)) == 0:
            if result.value:
                found.append(result.value)
            ctypes.windll.ole32.CoTaskMemFree(result)
    return found


def personal_folders(home: Path | None = None) -> tuple[str, ...]:
    """The folders to protect, as normalised text. Building these names accesses nothing."""
    base = home or Path.home()
    roots = [base / name for name in PERSONAL_NAMES]
    # Cloud-synchronised copies of the same folders.
    roots += [base / "OneDrive" / name for name in PERSONAL_NAMES]
    return tuple(os.path.normcase(os.path.abspath(root)) for root in roots)  # noqa: PTH100 - no filesystem access


_protected: list[str] = [*personal_folders(), *(_normalise(item) for item in known_folder_paths())]
_installed = False


def protect(extra: Iterable[str]) -> None:
    _protected.extend(os.path.normcase(os.path.abspath(item)) for item in extra)  # noqa: PTH100


def is_personal(value: Any) -> bool:
    if not isinstance(value, str | bytes | os.PathLike):
        return False
    try:
        text = _normalise(value)
    except (ValueError, OSError):
        return False
    return any(text == root or text.startswith(root + os.sep) for root in _protected)


def _flatten(values: Any) -> Iterable[Any]:
    for item in values:
        if isinstance(item, list | tuple):
            yield from _flatten(item)
        else:
            yield item


def mentions_personal(command: Any) -> bool:
    """True if a protected folder appears anywhere in command text.

    On Windows the audit event for a new process carries one joined command line, not a list.
    """
    if not isinstance(command, str | bytes | os.PathLike):
        return False
    text = os.path.normcase(os.fsdecode(command))
    return any(re.search(re.escape(root) + r"(?=$|[\\/\"' ])", text) for root in _protected)


def _hook(event: str, arguments: tuple[Any, ...]) -> None:
    if event in _PROCESS_EVENTS:
        blocked = any(is_personal(item) or mentions_personal(item) for item in _flatten(arguments))
    else:
        blocked = event in _EVENTS and any(is_personal(item) for item in arguments)
    if blocked:
        raise PersonalFolderAccess(f"a test tried to access a personal folder ({event})")


def install() -> None:
    global _installed
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True
