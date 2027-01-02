"""A temporary folder for this run only, and the removal of what a crashed run left behind.

An unlocked copy of an open document lives there while its editor runs, so a crash must not leave it on the disk. Two
copies of the application may run at once (each with its own data folder), so a folder is removed only when the process
that made it is gone.
"""

import contextlib
import os
import re
import secrets
import shutil
import time
from pathlib import Path

import psutil

_NAME = re.compile(r"run-(\d{1,10})-[0-9a-f]{16}")
# Folders written directly in the parent by earlier versions, which did not record their process.
_EARLIER = re.compile(r"(live-office-|office-check-|mac-office-)")
_EARLIER_SECONDS = 24 * 3600


def _abandoned(entry: Path) -> bool:
    if entry.is_symlink() or not entry.is_dir():
        return False
    changed = entry.stat().st_mtime
    match = _NAME.fullmatch(entry.name)
    if match is None:
        return _EARLIER.match(entry.name) is not None and changed < time.time() - _EARLIER_SECONDS
    try:
        started = psutil.Process(int(match[1])).create_time()
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False
    # The number was given to a newer process. Two seconds allow for the clocks' rounding.
    return started > entry.stat().st_birthtime + 2 if hasattr(entry.stat(), "st_birthtime") else False


def remove_leftovers(parent: Path) -> int:
    """Removes folders of runs that ended without cleaning up. Returns how many."""
    removed = 0
    for entry in list(parent.iterdir()):
        with contextlib.suppress(OSError):
            if _abandoned(entry):
                shutil.rmtree(entry)
                removed += 1
    return removed


def remove_editor_leftovers(folder: Path) -> int:
    """Removes the editors' working folders from a data folder's `tmp`. Call it only while holding that folder's
    instance lock: then no running copy owns them.

    A computer that was switched off with documents open leaves them. The engine's font cache in them has links and is
    readable by others, which the check of private folders refuses: the application could not start again until someone
    removed them by hand. Unsaved work is not here but in the encrypted recovery copies.
    """
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        return 0
    removed = 0
    for entry in list(folder.iterdir()):
        if _EARLIER.match(entry.name) and entry.is_dir() and not entry.is_symlink() and not entry.is_junction():
            shutil.rmtree(entry, ignore_errors=True)
            removed += not entry.exists()
    return removed


def open_run_folder(parent: Path) -> Path:
    folder = parent / f"run-{os.getpid()}-{secrets.token_hex(8)}"
    folder.mkdir(mode=0o700)
    return folder
