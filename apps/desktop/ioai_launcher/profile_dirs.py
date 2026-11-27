"""A fresh WebView2 profile per launch inside the application data folder, with cleanup after crashes.

A held lock file marks a profile as in use, so one instance never removes another's profile. Only
directories this module named are deleted, and links are never followed.
"""

import re
import secrets
import shutil
import sys
from pathlib import Path
from typing import IO

from core.private_dirs import ensure_private_directory

_NAME = re.compile(r"profile-[0-9a-f]{32}")


def try_lock(handle: IO[bytes]) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def remove_stale_profiles(root: Path) -> int:
    """Deletes profiles whose owner no longer holds the lock. Returns how many were removed."""
    removed = 0
    if not root.is_dir() or _is_link(root):
        return 0
    for entry in root.iterdir():
        if not _NAME.fullmatch(entry.name) or _is_link(entry) or not entry.is_dir():
            continue
        lock_path = root / f"{entry.name}.lock"
        try:
            with lock_path.open("a+b") as handle:
                if not try_lock(handle):
                    continue
                shutil.rmtree(entry, ignore_errors=True)
            if not entry.exists():
                lock_path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    # Lock files left behind when the window library already deleted the profile.
    for lock_path in root.glob("profile-*.lock"):
        if not (root / lock_path.stem).exists():
            try:
                lock_path.unlink()
            except OSError:
                continue
    return removed


class ProfileDirectory:
    def __init__(self, root: Path) -> None:
        # Profiles hold page cache and state: readable by the current user only (SR-21).
        ensure_private_directory(root)
        name = f"profile-{secrets.token_hex(16)}"
        self.path = root / name
        self._lock_path = root / f"{name}.lock"
        self._handle: IO[bytes] | None = self._lock_path.open("a+b")
        if not try_lock(self._handle):
            raise OSError("new profile is already locked")
        self.path.mkdir()

    def close(self) -> bool:
        """Idempotent. False if files remain; the next launch removes them."""
        shutil.rmtree(self.path, ignore_errors=True)
        if self._handle is not None:
            self._handle.close()
            self._handle = None
        if self.path.exists():
            return False
        self._lock_path.unlink(missing_ok=True)
        return True
