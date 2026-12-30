"""Bounded, profile-local file history. File contents never enter the recent list."""

from pathlib import Path

from django.db import DatabaseError, transaction
from django.utils import timezone

from jobs.database import retry_on_lock
from jobs.models import RecentFile

MAX_RECENT = 50
MAX_PINNED = 10


def pin(recent_id: int, pinned: bool) -> bool:
    def write() -> bool:
        with transaction.atomic():
            entries = RecentFile.objects.filter(pk=recent_id)
            if pinned and RecentFile.objects.filter(pinned=True).exclude(pk=recent_id).count() >= MAX_PINNED:
                return False
            return bool(entries.update(pinned=pinned))
    return retry_on_lock(write)


def record_export(path: Path) -> None:
    """A history failure cannot undo a successfully published export."""
    try:
        record_opened(path)
    except DatabaseError:
        import logging

        logging.getLogger("ioai.recent").warning("recent_export_not_recorded")



def record_opened(path: Path) -> None:
    def write() -> None:
        with transaction.atomic():
            RecentFile.objects.update_or_create(
                path=str(path), defaults={"name": path.name[:255], "opened_at": timezone.now()}
            )
            keep = RecentFile.objects.order_by("-pinned", "-opened_at", "-pk").values("pk")[:MAX_RECENT]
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
