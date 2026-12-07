"""Restoring unsaved work that LibreOffice left behind (ADR 0003, review L2).

`engine.editor` moves the profile of an editor that ended with recovery data into a private folder. This module lists
the documents found there and copies one out to a NEW file the user chooses. Nothing is opened, parsed or executed
here, and nothing is removed unless the user confirms it.
"""

import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from core.atomic import atomic_output
from core.document_access import ALLOWED_SUFFIXES, AccessError, validate_output_path
from engine.editor import _PROFILE_NAME, recovery_root_for

MAX_ITEMS = 100


class RecoveryError(Exception):
    """Carries only a fixed code, never a path."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Item:
    set_id: str
    name: str
    suffix: str
    size: int
    preserved_at: str


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _set_folder(profiles_root: Path, set_id: str) -> Path:
    root = recovery_root_for(profiles_root)
    folder = root / set_id
    if not _PROFILE_NAME.fullmatch(set_id) or _is_link(root) or _is_link(folder) or not folder.is_dir():
        raise RecoveryError("unknown_recovery")
    return folder


def _documents(folder: Path) -> list[Path]:
    """Documents in `user/backup`. LibreOffice may nest them one level; links are never followed."""
    backup = folder / "user" / "backup"
    if _is_link(folder / "user") or _is_link(backup) or not backup.is_dir():
        return []
    found = []
    for entry in sorted(backup.iterdir()):
        if _is_link(entry) or not entry.is_file():
            continue
        if entry.suffix.lower() in ALLOWED_SUFFIXES:
            found.append(entry)
    return found


def list_items(profiles_root: Path) -> list[Item]:
    """Newest first."""
    root = recovery_root_for(profiles_root)
    if _is_link(root) or not root.is_dir():
        return []
    items: list[Item] = []
    try:
        folders = sorted(root.iterdir(), key=lambda entry: entry.stat().st_mtime, reverse=True)
        for folder in folders:
            if not _PROFILE_NAME.fullmatch(folder.name) or _is_link(folder) or not folder.is_dir():
                continue
            preserved = datetime.fromtimestamp(folder.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            items.extend(
                Item(folder.name, path.name, path.suffix.lower(), path.stat().st_size, preserved)
                for path in _documents(folder)
            )
    except OSError:
        return items[:MAX_ITEMS]
    return items[:MAX_ITEMS]


def find(profiles_root: Path, set_id: str, name: str) -> Path:
    """The recovery file, matched against the listing: a name sent by the page never builds a path."""
    for path in _documents(_set_folder(profiles_root, set_id)):
        if path.name == name:
            return path
    raise RecoveryError("unknown_recovery")


def export(profiles_root: Path, set_id: str, name: str, target: Path) -> Path:
    """Copies the recovery file to a NEW file. An existing file is never replaced; the recovery file stays."""
    source = find(profiles_root, set_id, name)
    try:
        checked = validate_output_path(str(target), source.suffix.lower())
    except AccessError as error:
        raise RecoveryError("target_exists" if error.code == "target_exists" else "save_location_refused") from error
    try:
        with atomic_output(checked) as partial:
            shutil.copyfile(source, partial)
    except FileExistsError as error:
        raise RecoveryError("target_exists") from error
    except OSError as error:
        raise RecoveryError("save_failed") from error
    return checked


def discard(profiles_root: Path, set_id: str, *, confirm: bool) -> None:
    if confirm is not True:
        raise RecoveryError("confirmation_required")
    folder = _set_folder(profiles_root, set_id)
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        raise RecoveryError("discard_failed")
