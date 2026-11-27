"""The local SQLite database: private location, migrations, backups and bounded lock retries (V3-DB)."""

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from django.core.management import call_command
from django.db import DatabaseError, OperationalError, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from core.atomic import atomic_output

DATABASE_NAME = "app.sqlite3"
LOCK_ATTEMPTS = 5


class StorageError(RuntimeError):
    """Carries only a fixed code."""


def configure(path: Path | None) -> None:
    """Points the default connection at `path`. With no path, every database use fails."""
    connections["default"].close()
    # New per-thread connections copy this dictionary.
    connections.settings["default"]["NAME"] = str(path) if path else ""
    connections["default"].settings_dict["NAME"] = str(path) if path else ""


def retry_on_lock[T](operation: Callable[[], T], attempts: int = LOCK_ATTEMPTS, delay: float = 0.05) -> T:
    """For short, repeatable transactions. SQLite already waits `busy_timeout` inside each attempt."""
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except OperationalError as error:
            if "locked" not in str(error) or attempt == attempts:
                raise
            time.sleep(delay * attempt)
    raise AssertionError("unreachable")


def backup(
    source: Path, destination: Path, progress: Callable[[int], None] | None = None, pages_per_step: int = 64
) -> int:
    """A consistent online copy using the SQLite backup API, published atomically. Returns its size.

    `progress` receives a percentage and may raise to abandon the backup.
    """
    with atomic_output(destination) as temporary:
        reader = sqlite3.connect(source, timeout=5)
        try:
            writer = sqlite3.connect(temporary)
            try:
                def report(_: int, remaining: int, total: int) -> None:
                    if progress is not None and total:
                        progress(int(100 * (total - remaining) / total))

                reader.backup(writer, pages=pages_per_step, progress=report)
                if writer.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise StorageError("backup_failed_check")
            finally:
                writer.close()
        finally:
            reader.close()
    return destination.stat().st_size


def check_integrity(path: Path) -> None:
    """Runs on a connection we close ourselves, before Django opens the file.

    If Django's `init_command` fails on a damaged file, the new connection is never closed and the file
    stays locked. The check is also read-only, so a damaged file is not modified.
    """
    try:
        reader = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            healthy = reader.execute("PRAGMA quick_check").fetchone() == ("ok",)
        finally:
            reader.close()
    except sqlite3.DatabaseError as error:
        raise StorageError("database_unavailable") from error
    if not healthy:
        raise StorageError("database_damaged")


def open_database(directory: Path) -> Path:
    """Checks, backs up and migrates the database. A damaged or newer database is left untouched."""
    path = directory / DATABASE_NAME
    existed = path.is_file()
    if existed:
        check_integrity(path)
    configure(path)
    try:
        connection = connections["default"]
        executor = MigrationExecutor(connection)
        known = set(executor.loader.disk_migrations)
        applied = {key for key in MigrationRecorder(connection).applied_migrations() if key[0] == "jobs"}
        if applied - known:
            # Written by a newer version of the application.
            raise StorageError("database_newer")
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if pending:
            if existed and applied:
                backup(path, directory / f"before-migration-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.sqlite3")
            call_command("migrate", verbosity=0, interactive=False)
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode")
            if cursor.fetchone() != ("wal",):
                raise StorageError("database_wal_unavailable")
    except (DatabaseError, sqlite3.DatabaseError) as error:
        raise StorageError("database_unavailable") from error
    finally:
        connections["default"].close()
    return path
