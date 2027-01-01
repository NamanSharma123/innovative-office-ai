"""SQLite persistence, backups, atomic outputs and private folders (TEST-DB-01, TEST-SEC-09)."""

import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import OperationalError, connection, connections
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.atomic import atomic_output
from core.private_dirs import PrivateDirectoryError, ensure_private_directory, verify_private_directory
from jobs import database, recent
from jobs.kinds import KEEP_BACKUPS, prune_backups
from jobs.models import Job, JobState, RecentFile

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[Path]:
    path = database.open_database(ensure_private_directory(tmp_path / "db हिन्दी"))
    yield path
    database.configure(None)


def pragma(name: str) -> object:
    with connection.cursor() as cursor:
        cursor.execute(f"PRAGMA {name}")
        return cursor.fetchone()[0]


def test_wal_and_safety_pragmas(storage: Path) -> None:
    assert (pragma("journal_mode"), pragma("synchronous"), pragma("foreign_keys")) == ("wal", 2, 1)
    assert pragma("busy_timeout") == 5000


def test_without_configuration_the_database_cannot_be_used() -> None:
    from django.core.exceptions import ImproperlyConfigured

    database.configure(None)
    with pytest.raises(ImproperlyConfigured):
        Job.objects.count()


def test_reopening_is_idempotent_and_keeps_data(storage: Path) -> None:
    Job.objects.create(id="a" * 32, kind="k", created_at=timezone.now())
    database.open_database(storage.parent)
    assert Job.objects.count() == 1
    assert list(storage.parent.glob("before-migration-*")) == [], "nothing pending, so no migration backup"


def test_damaged_database_is_refused_and_left_untouched(tmp_path: Path) -> None:
    folder = tmp_path / "db"
    folder.mkdir()
    damaged = b"this is not a database" * 500
    (folder / database.DATABASE_NAME).write_bytes(damaged)
    with pytest.raises(database.StorageError, match="database_unavailable|database_damaged"):
        database.open_database(folder)
    database.configure(None)
    assert (folder / database.DATABASE_NAME).read_bytes() == damaged


def test_database_from_a_newer_version_is_refused(storage: Path) -> None:
    with sqlite3.connect(storage) as raw:
        raw.execute("INSERT INTO django_migrations (app, name, applied) VALUES ('jobs', '9999_future', '2030-01-01')")
    raw.close()
    with pytest.raises(database.StorageError, match="database_newer"):
        database.open_database(storage.parent)


def query_plan(queryset: object) -> str:
    return str(queryset.explain())  # type: ignore[attr-defined]


def test_dispatcher_listing_and_recent_queries_use_indexes(storage: Path) -> None:
    now = timezone.now()
    Job.objects.bulk_create(
        [
            Job(id=f"{i:032x}", kind="k", state=JobState.SUCCEEDED, created_at=now - timedelta(seconds=i))
            for i in range(500)
        ],
        batch_size=100,
    )
    dispatch = Job.objects.filter(state=JobState.QUEUED).order_by("created_at").values_list("pk", flat=True)[:2]
    listing = Job.objects.order_by("-created_at")[:50]
    latest = RecentFile.objects.order_by("-opened_at", "-pk")[:50]
    assert "job_state_created" in query_plan(dispatch)
    assert "job_created" in query_plan(listing) and "TEMP B-TREE" not in query_plan(listing)
    assert "recent_opened" in query_plan(latest)


def test_listing_uses_one_query(storage: Path) -> None:
    from jobs.views import JobListView, JobSerializer

    Job.objects.bulk_create([Job(id=f"{i:032x}", kind="k", created_at=timezone.now()) for i in range(60)])
    view = JobListView()
    view.kwargs = {}
    with CaptureQueriesContext(connection) as captured:
        rows = JobSerializer(view.get_queryset(), many=True).data
    assert len(rows) == 50 and len(captured) == 1


def test_lock_retry_is_bounded() -> None:
    calls: list[int] = []

    def locked_twice() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise OperationalError("database is locked")
        return "ok"

    assert database.retry_on_lock(locked_twice, delay=0) == "ok" and len(calls) == 3

    def always_locked() -> None:
        calls.append(1)
        raise OperationalError("database is locked")

    calls.clear()
    with pytest.raises(OperationalError):
        database.retry_on_lock(always_locked, delay=0)
    assert len(calls) == database.LOCK_ATTEMPTS
    calls.clear()

    def other() -> None:
        calls.append(1)
        raise OperationalError("no such table")

    with pytest.raises(OperationalError):
        database.retry_on_lock(other, delay=0)
    assert len(calls) == 1


def test_a_writer_waits_for_a_real_lock(storage: Path) -> None:
    holder = sqlite3.connect(storage, check_same_thread=False, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    release = threading.Timer(0.5, lambda: holder.execute("COMMIT"))
    release.start()
    try:
        Job.objects.create(id="b" * 32, kind="k", created_at=timezone.now())
    finally:
        release.join()
        holder.close()
    assert Job.objects.filter(pk="b" * 32).exists()


def test_backup_is_consistent_atomic_and_never_overwrites(storage: Path, tmp_path: Path) -> None:
    Job.objects.create(id="c" * 32, kind="k", created_at=timezone.now())
    target = tmp_path / "copy.sqlite3"
    assert database.backup(storage, target) == target.stat().st_size
    reader = sqlite3.connect(target)
    assert reader.execute("SELECT id FROM jobs_job").fetchall() == [("c" * 32,)]
    reader.close()
    with pytest.raises(FileExistsError):
        database.backup(storage, target)

    def abandon(_: int) -> None:
        raise KeyboardInterrupt

    other = tmp_path / "abandoned.sqlite3"
    with pytest.raises(KeyboardInterrupt):
        database.backup(storage, other, progress=abandon, pages_per_step=1)
    assert not other.exists() and list(tmp_path.glob(".ioai-*")) == []


def test_only_our_old_backups_are_pruned(tmp_path: Path) -> None:
    names = [f"app-202601{day:02d}T000000Z-0000000{day % 10}.sqlite3" for day in range(1, 9)]
    for name in [*names, "my-own-copy.sqlite3", "app-notes.txt"]:
        (tmp_path / name).write_bytes(b"x")
    prune_backups(tmp_path)
    remaining = sorted(path.name for path in tmp_path.iterdir())
    assert remaining == sorted([*names[-KEEP_BACKUPS:], "my-own-copy.sqlite3", "app-notes.txt"])


def test_recent_files_are_deduplicated_and_bounded(storage: Path, tmp_path: Path) -> None:
    for index in range(recent.MAX_RECENT + 5):
        recent.record_opened(tmp_path / f"दस्तावेज़ {index}.docx")
    recent.record_opened(tmp_path / "दस्तावेज़ 10.docx")
    listed = recent.recent_files()
    assert len(listed) == recent.MAX_RECENT and listed[0].name == "दस्तावेज़ 10.docx"
    assert len({item.path for item in listed}) == recent.MAX_RECENT
    assert len(recent.recent_files(3)) == 3


def test_atomic_output_keeps_the_original_on_failure(tmp_path: Path) -> None:
    target = tmp_path / "report.docx"
    target.write_bytes(b"original")
    with pytest.raises(FileExistsError), atomic_output(target):
        pass
    with pytest.raises(RuntimeError), atomic_output(target, overwrite=True) as partial:
        partial.write_bytes(b"half")
        raise RuntimeError("disk full")
    assert target.read_bytes() == b"original" and list(tmp_path.iterdir()) == [target]
    with atomic_output(target, overwrite=True) as partial:
        partial.write_bytes(b"complete")
    assert target.read_bytes() == b"complete" and list(tmp_path.iterdir()) == [target]


def test_atomic_output_does_not_replace_a_file_created_meanwhile(tmp_path: Path) -> None:
    target = tmp_path / "new.docx"
    with pytest.raises(FileExistsError), atomic_output(target) as partial:
        partial.write_bytes(b"ours")
        target.write_bytes(b"someone else's")
    assert target.read_bytes() == b"someone else's" and list(tmp_path.iterdir()) == [target]


@windows_only
def test_private_folder_access_list_checked_independently(tmp_path: Path) -> None:
    """TEST-SEC-09: verified with icacls, not only with the code that sets it."""
    folder = ensure_private_directory(tmp_path / "private")
    (folder / "inside.txt").write_text("x", encoding="utf-8")
    for path in (folder, folder / "inside.txt"):
        listing = subprocess.run(  # noqa: S603 - fixed arguments, test-created path
            ["icacls.exe", str(path)], capture_output=True, text=True, check=True  # noqa: S607
        ).stdout
        entries = [line for line in listing.replace(str(path), "").splitlines() if ":(" in line]
        assert len(entries) == 2, listing
        assert not any(group in listing for group in ("Everyone", "BUILTIN\\Users", "Authenticated Users"))


@windows_only
def test_a_widened_access_list_is_detected_and_repaired(tmp_path: Path) -> None:
    """TEST-SEC-09"""
    folder = ensure_private_directory(tmp_path / "private")
    subprocess.run(  # noqa: S603 - fixed arguments; S-1-1-0 is Everyone
        ["icacls.exe", str(folder), "/grant", "*S-1-1-0:(OI)(CI)R"], capture_output=True, check=True  # noqa: S607
    )
    with pytest.raises(PrivateDirectoryError, match="access_list_too_broad"):
        verify_private_directory(folder)
    ensure_private_directory(folder)


@windows_only
def test_a_junction_is_not_accepted_as_a_private_folder(tmp_path: Path) -> None:
    """TEST-SEC-09"""
    (tmp_path / "elsewhere").mkdir()
    subprocess.run(  # noqa: S603 - fixed arguments
        ["cmd.exe", "/c", "mklink", "/J", str(tmp_path / "tmp"), str(tmp_path / "elsewhere")],  # noqa: S607
        capture_output=True, check=True,
    )
    with pytest.raises(PrivateDirectoryError, match="not_a_plain_directory"):
        ensure_private_directory(tmp_path / "tmp")


def test_an_older_database_is_copied_before_it_is_changed(storage: Path) -> None:
    """An upgrade keeps the jobs and leaves the earlier database beside the new one."""
    Job.objects.create(id="c" * 32, kind="k", created_at=timezone.now())
    call_command("migrate", "jobs", "0002", verbosity=0, interactive=False)
    connections["default"].close()
    database.open_database(storage.parent)
    (earlier,) = storage.parent.glob("before-migration-*.sqlite3")
    with sqlite3.connect(earlier) as raw:
        names = {name for (name,) in raw.execute("SELECT name FROM django_migrations WHERE app='jobs'")}
        kept = raw.execute("SELECT count(*) FROM jobs_job").fetchone()
    raw.close()
    assert "0002_recentfile_pinned" in names and "0003_recentfile_history" not in names and kept == (1,)
    assert Job.objects.filter(id="c" * 32).exists()
