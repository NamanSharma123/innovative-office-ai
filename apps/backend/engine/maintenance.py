"""What the application stores, and what it may safely delete.

Never deleted here: the database, its backups, logs (bounded by rotation), recovery data, and working copies that hold
changes. The preview and the cleanup use the same selection, so the preview does not promise something else.
"""

import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from engine.editor import removable_profiles, remove_unused_profiles
from engine.workcopy import WorkCopies

# Folder name in the data directory, and the identifier the UI knows it by.
CATEGORIES = (
    ("tmp", "temporary"), ("editor-profiles", "editor_profiles"), ("workcopies", "working_copies"),
    ("editor-profiles-recoverable", "recovery"), ("db", "database"), ("backups", "backups"), ("logs", "logs"),
)


@dataclass(frozen=True)
class Category:
    id: str
    bytes: int
    removable_bytes: int
    removable_items: int


def _walk(path: Path) -> Iterator[tuple[int, float]]:
    """(size, modification time) of every file. Links are not followed; entries that vanish are skipped."""
    pending = [path]
    while pending:
        current = pending.pop()
        try:
            if current.is_symlink() or current.is_junction():
                continue
            if current.is_dir():
                pending.extend(current.iterdir())
                yield 0, current.stat().st_mtime
            else:
                info = current.stat()
                yield info.st_size, info.st_mtime
        except OSError:
            continue


def tree_size(path: Path) -> int:
    return sum(size for size, _ in _walk(path))


def _old_temporary(folder: Path, retention_seconds: float, jobs_active: bool) -> list[Path]:
    """Entries of the temporary folder with nothing newer than the retention. None while a job is running."""
    if jobs_active or not folder.is_dir() or folder.is_symlink() or folder.is_junction():
        return []
    limit = time.time() - retention_seconds
    return [
        entry for entry in folder.iterdir()
        if not entry.is_symlink() and not entry.is_junction()
        and max((changed for _, changed in _walk(entry)), default=limit) < limit
    ]


def _removable(
    data: Path, workcopies: WorkCopies, retention_seconds: float, jobs_active: bool
) -> dict[str, list[Path]]:
    return {
        "temporary": _old_temporary(data / "tmp", retention_seconds, jobs_active),
        "editor_profiles": removable_profiles(data / "editor-profiles"),
        "working_copies": workcopies.prunable(retention_seconds),
    }


def usage(data: Path, workcopies: WorkCopies, retention_seconds: float, jobs_active: bool) -> list[Category]:
    removable = _removable(data, workcopies, retention_seconds, jobs_active)
    return [
        Category(
            identifier, tree_size(data / folder),
            sum(tree_size(path) for path in removable.get(identifier, [])), len(removable.get(identifier, [])),
        )
        for folder, identifier in CATEGORIES
    ]


def clean(data: Path, workcopies: WorkCopies, retention_seconds: float, jobs_active: bool) -> int:
    """Removes what `usage` reports as removable and returns the bytes actually freed."""
    removable = _removable(data, workcopies, retention_seconds, jobs_active)
    before = {path: tree_size(path) for paths in removable.values() for path in paths}
    for path in removable["temporary"]:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    profiles = data / "editor-profiles"
    remove_unused_profiles(profiles)
    workcopies.prune_clean(retention_seconds)
    return sum(size - (tree_size(path) if path.exists() else 0) for path, size in before.items())
