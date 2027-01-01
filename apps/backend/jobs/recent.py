"""Bounded, profile-local file history. File contents never enter the recent list."""

import sys
from datetime import UTC, datetime
from pathlib import Path

from django.db import DatabaseError, transaction
from django.utils import timezone

from core.document_access import AccessError, validate_document_path
from jobs.database import retry_on_lock
from jobs.models import RecentFile

MAX_RECENT = 50
MAX_PINNED = 10
MAX_FAVORITES = 20
# Where macOS and Linux attach other volumes. Listing must never wait for, or contact, a network share.
_ATTACHED = ("/Volumes/", "/Network/", "/net/", "/mnt/", "/media/", "/run/media/")


def file_facts(entry: RecentFile) -> dict[str, object]:
    """Size and change time of a listed file, or that it is gone. Never its path; nothing when it is not checked."""
    raw = str(entry.path)
    if sys.platform != "win32" and raw.startswith(_ATTACHED):
        return {}
    try:
        info = validate_document_path(raw).stat()
    except AccessError as error:
        return {"missing": True} if error.code == "not_found" else {}
    except OSError:
        return {}
    return {"size": info.st_size, "modified_at": datetime.fromtimestamp(info.st_mtime, UTC).isoformat()}


def relocate(recent_id: int, chosen: Path) -> bool:
    """Points one entry at the file the user picked. Only the list changes. False if the entry is gone."""

    def write() -> bool:
        with transaction.atomic():
            entry = RecentFile.objects.filter(pk=recent_id).first()
            if entry is None:
                return False
            RecentFile.objects.filter(path=str(chosen)).exclude(pk=recent_id).delete()
            entry.path, entry.name = str(chosen), chosen.name[:255]
            entry.save(update_fields=["path", "name"])
            return True

    return retry_on_lock(write)


def pin(recent_id: int, pinned: bool) -> bool:
    def write() -> bool:
        with transaction.atomic():
            entries = RecentFile.objects.filter(pk=recent_id)
            if pinned and RecentFile.objects.filter(pinned=True).exclude(pk=recent_id).count() >= MAX_PINNED:
                return False
            return bool(entries.update(pinned=pinned))
    return retry_on_lock(write)


def set_favorite(recent_id: int, favorite: bool) -> bool:
    """Favourites keep their place in the date order; pins move to the top. False if the entry is gone or 20 exist."""

    def write() -> bool:
        with transaction.atomic():
            others = RecentFile.objects.filter(favorite=True).exclude(pk=recent_id)
            if favorite and others.count() >= MAX_FAVORITES:
                return False
            return bool(RecentFile.objects.filter(pk=recent_id).update(favorite=favorite))

    return retry_on_lock(write)


def history(entry: RecentFile) -> dict[str, object]:
    """What the list says beyond the file itself. The folder is its own name only, never the path to it."""
    found: dict[str, object] = {"folder": Path(str(entry.path)).parent.name[:255]}
    if entry.favorite:
        found["favorite"] = True
    if entry.created_at:
        found["created_at"] = entry.created_at.isoformat()
    if entry.last_opened_at:
        found["last_opened_at"] = entry.last_opened_at.isoformat()
    return found


def record_export(path: Path) -> None:
    """A history failure cannot undo a successfully published export. Saving never replaces a file, so it is new."""
    try:
        _record(path, "created_at")
    except DatabaseError:
        import logging

        logging.getLogger("ioai.recent").warning("recent_export_not_recorded")


def entry_id(path: Path) -> int | None:
    """The list entry of a file just saved, so that the screen can offer to show it. None if it was not recorded."""
    try:
        return RecentFile.objects.filter(path=str(path)).values_list("pk", flat=True).first()
    except DatabaseError:
        return None


def record_opened(path: Path) -> None:
    _record(path, "last_opened_at")


def _record(path: Path, event: str) -> None:
    def write() -> None:
        now = timezone.now()
        with transaction.atomic():
            RecentFile.objects.update_or_create(
                path=str(path), defaults={"name": path.name[:255], "opened_at": now, event: now}
            )
            keep = RecentFile.objects.order_by("-pinned", "-favorite", "-opened_at", "-pk").values("pk")[:MAX_RECENT]
            RecentFile.objects.exclude(pk__in=keep).delete()

    retry_on_lock(write)


def forget(recent_id: int | None = None) -> int:
    """Removes one entry, or all of them. Only the list changes: no file is touched."""

    def write() -> int:
        entries = RecentFile.objects.all() if recent_id is None else RecentFile.objects.filter(pk=recent_id)
        return int(entries.delete()[0])

    return retry_on_lock(write)


def recent_files(limit: int = MAX_RECENT) -> list[RecentFile]:
    return list(RecentFile.objects.order_by("-pinned", "-opened_at", "-pk")[: max(0, min(limit, MAX_RECENT))])
