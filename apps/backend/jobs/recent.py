"""Recent-file state. Nothing records into it until documents can be opened (P1-10)."""

from pathlib import Path

from django.db import transaction
from django.utils import timezone

from jobs.database import retry_on_lock
from jobs.models import RecentFile

MAX_RECENT = 50


def record_opened(path: Path) -> None:
    def write() -> None:
        with transaction.atomic():
            RecentFile.objects.update_or_create(
                path=str(path), defaults={"name": path.name[:255], "opened_at": timezone.now()}
            )
            keep = RecentFile.objects.order_by("-opened_at", "-pk").values("pk")[:MAX_RECENT]
            RecentFile.objects.exclude(pk__in=keep).delete()

    retry_on_lock(write)


def recent_files(limit: int = MAX_RECENT) -> list[RecentFile]:
    return list(RecentFile.objects.order_by("-opened_at", "-pk")[: max(0, min(limit, MAX_RECENT))])
