"""Access grants for documents the user picked (SR-07, TB3).

Paths enter only from the operating system's picker. The UI receives an opaque ID and the file name,
never a path, and every later use validates the path again and checks it is still the same file.
"""

import os
import re
import secrets
import stat
import sys
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

ALLOWED_SUFFIXES = (".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm", ".odt", ".ods", ".odp", ".pdf")
MAX_GRANTS = 256
MAX_PATH_CHARS = 32_000
_DRIVE_PATH = re.compile(r"[A-Za-z]:[\\/]")
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "0123456789¹²³"}
)
_DRIVE_REMOTE = 4
# Opening a file with any of these makes Windows fetch its content, possibly from a network (review H3).
_RECALL_ATTRIBUTES = 0x00001000 | 0x00040000 | 0x00400000  # offline, recall on open, recall on data access
_REPARSE_ATTRIBUTE = 0x00000400
# Cloud-provider tags (0x9000?01A) with local content are ordinary files in synchronised folders.
_CLOUD_TAG_MASK, _CLOUD_TAG = 0xFFFF0FFF, 0x9000001A
# The file dialog downloads a typed web address into the browser cache and returns that local copy (H4).
_DOWNLOAD_CACHE_FOLDERS = frozenset({"inetcache", "temporary internet files"})


class AccessError(Exception):
    """Carries only a fixed code; never a path."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _on_network_drive(drive_root: str) -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    return int(ctypes.windll.kernel32.GetDriveTypeW(drive_root)) == _DRIVE_REMOTE


def _check_text(raw: str) -> None:
    if not raw or len(raw) > MAX_PATH_CHARS or any(ord(char) < 32 for char in raw):
        raise AccessError("invalid_path")
    if raw.startswith(("\\\\", "//")):
        # UNC shares and the \\?\ and \\.\ device namespaces.
        raise AccessError("network_or_device_path")
    if sys.platform == "win32":
        if not _DRIVE_PATH.match(raw):
            raise AccessError("not_absolute")
        parts = re.split(r"[\\/]", raw[3:])
    else:
        if not raw.startswith("/"):
            raise AccessError("not_absolute")
        parts = raw[1:].split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise AccessError("traversal")
        if sys.platform == "win32":
            if any(char in part for char in ':*?"<>|'):
                # Includes NTFS alternate data streams.
                raise AccessError("invalid_name")
            if part.endswith((".", " ")) or part.split(".", 1)[0].rstrip().upper() in _RESERVED:
                raise AccessError("invalid_name")


def _check_allowed(path: Path, suffixes: tuple[str, ...] = ALLOWED_SUFFIXES) -> None:
    if path.suffix.lower() not in suffixes:
        raise AccessError("unsupported_type")
    if any(part.lower() in _DOWNLOAD_CACHE_FOLDERS for part in path.parts[:-1]):
        raise AccessError("download_cache")


def _check_attributes(attributes: int, reparse_tag: int) -> None:
    if attributes & _RECALL_ATTRIBUTES:
        raise AccessError("not_stored_locally")
    if attributes & _REPARSE_ATTRIBUTE and reparse_tag & _CLOUD_TAG_MASK != _CLOUD_TAG:
        raise AccessError("special_file")


def _check_folders(path: Path) -> None:
    """Folders that are special reparse points (other than cloud-sync folders) are refused too."""
    # Walk from the root and reject an unsafe component before querying any descendant.
    # Even a metadata lookup beneath a redirected directory can reach the network.
    for folder in reversed(path.parents):
        if folder.is_symlink() or folder.is_junction():
            raise AccessError("link")
        info = folder.lstat()
        _check_attributes(
            getattr(info, "st_file_attributes", 0) & _REPARSE_ATTRIBUTE, getattr(info, "st_reparse_tag", 0)
        )


def validate_document_path(raw: str, suffixes: tuple[str, ...] = ALLOWED_SUFFIXES) -> Path:
    """Returns the path of an existing regular document file on a local drive, reached without links."""
    _check_text(raw)
    path = Path(raw)
    _check_allowed(path, suffixes)
    if sys.platform == "win32" and _on_network_drive(raw[:2] + "\\"):
        raise AccessError("network_or_device_path")
    try:
        # From the drive root downward: examining "link\file" would already follow "link", possibly to a
        # network share, so every folder must be shown to be real before anything beneath it is touched.
        _check_folders(path)
        if path.is_symlink() or path.is_junction():
            raise AccessError("link")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise AccessError("not_a_file")
        _check_attributes(getattr(info, "st_file_attributes", 0), getattr(info, "st_reparse_tag", 0))
        resolved = path.resolve(strict=True)
    except FileNotFoundError as error:
        raise AccessError("not_found") from error
    except (OSError, ValueError) as error:
        raise AccessError("unreadable") from error
    if str(resolved).startswith("\\\\"):
        raise AccessError("network_or_device_path")
    # Short names are expanded by now: the rules must also hold for the real name.
    _check_text(str(resolved))
    _check_allowed(resolved, suffixes)
    return resolved


def validate_output_path(raw: str, suffix: str, suffixes: tuple[str, ...] = ALLOWED_SUFFIXES) -> Path:
    """A new file of the given type, in an existing local folder reached without links. Never an existing file."""
    _check_text(raw)
    path = Path(raw)
    if path.suffix.lower() != suffix:
        raise AccessError("unsupported_type")
    _check_allowed(path, suffixes)
    if sys.platform == "win32" and _on_network_drive(raw[:2] + "\\"):
        raise AccessError("network_or_device_path")
    try:
        _check_folders(path)
        if not path.parent.is_dir():
            raise AccessError("not_found")
        if path.is_symlink() or path.is_junction() or path.exists():
            raise AccessError("target_exists")
        parent = path.parent.resolve(strict=True)
    except FileNotFoundError as error:
        raise AccessError("not_found") from error
    except (OSError, ValueError) as error:
        raise AccessError("unreadable") from error
    if str(parent).startswith("\\\\"):
        raise AccessError("network_or_device_path")
    # The rules must also hold for the real names, with short names expanded.
    resolved = parent / path.name
    _check_text(str(resolved))
    _check_allowed(resolved, suffixes)
    return resolved


def _identity(info: os.stat_result) -> tuple[int, ...]:
    """Which file this is. Linux gives a deleted file's number to the next new file, so there the time of the last
    change counts too: a file changed in place since it was chosen must then be chosen again."""
    number = (info.st_dev, info.st_ino)
    return (*number, info.st_ctime_ns) if sys.platform == "linux" else number


@dataclass(frozen=True)
class Grant:
    document_id: str
    name: str


class GrantStore:
    """In memory only: grants end with the session. The oldest grant is dropped when full."""

    def __init__(self, capacity: int = MAX_GRANTS) -> None:
        self._capacity = capacity
        self._lock = threading.Lock()
        self._grants: OrderedDict[str, tuple[Path, tuple[int, ...], tuple[str, ...]]] = OrderedDict()

    def grant(self, raw_path: str, suffixes: tuple[str, ...] = ALLOWED_SUFFIXES) -> Grant:
        path = validate_document_path(raw_path, suffixes)
        info = path.stat()
        document_id = secrets.token_urlsafe(24)
        with self._lock:
            while len(self._grants) >= self._capacity:
                self._grants.popitem(last=False)
            self._grants[document_id] = (path, _identity(info), suffixes)
        return Grant(document_id, path.name)

    def resolve(self, document_id: str) -> Path:
        """Check again at use time: the file may have been replaced or turned into a link since the grant.

        A race remains between this check and the caller opening the file; callers that parse content
        must open it once and work from that handle or a private copy.
        """
        with self._lock:
            entry = self._grants.get(document_id)
        if entry is None:
            raise AccessError("unknown_document")
        path, identity, suffixes = entry
        current = validate_document_path(str(path), suffixes)
        info = current.stat()
        if _identity(info) != identity:
            raise AccessError("file_changed")
        return current

    def clear(self) -> None:
        with self._lock:
            self._grants.clear()


GRANTS = GrantStore()
