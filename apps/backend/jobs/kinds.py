"""The job kinds shipped in this build."""

import re
import time
from pathlib import Path

from jobs.database import StorageError, backup
from jobs.registry import JobContext, JobFailed, JobKind

BACKUP_KIND = "database_backup"
KEEP_BACKUPS = 5
_BACKUP_NAME = re.compile(r"app-\d{8}T\d{6}Z-[0-9a-f]{8}\.sqlite3")


def prune_backups(directory: Path, keep: int = KEEP_BACKUPS) -> None:
    """Removes only files this application named; the timestamp in the name gives the order."""
    ours = sorted(
        path for path in directory.iterdir() if _BACKUP_NAME.fullmatch(path.name) and not path.is_symlink()
    )
    for path in ours[:-keep]:
        path.unlink(missing_ok=True)


def database_backup_kind(database: Path, destination: Path) -> JobKind:
    """Copies the application's own database (job history and recent-file list), never user documents."""

    def run(context: JobContext) -> dict[str, object]:
        target = destination / f"app-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{context.job_id[:8]}.sqlite3"
        context.check()
        try:
            # One step: progress written to the same database would restart an incremental copy.
            size = backup(database, target, pages_per_step=-1)
        except (OSError, StorageError) as error:
            raise JobFailed("backup_failed") from error
        prune_backups(destination)
        return {"file_name": target.name, "bytes": size}

    return JobKind(BACKUP_KIND, timeout_seconds=120, handler=run)

