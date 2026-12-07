"""Review L2: the next launch must not delete an earlier editor's recovery data.

LibreOffice-written recovery data could NOT be produced under automation (AutoRecovery wrote nothing, even when its
own command was dispatched), so these tests place STAND-IN files at the documented locations (`user/backup`, and a
recovery list in the settings file). They prove the application's behaviour, not LibreOffice's recovery.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.private_dirs import ensure_private_directory
from engine import editor
from engine.editor import MAX_PRESERVED_PROFILES, recovery_root_for, remove_unused_profiles

NAME = "editor-{:032x}"


def make_profile(
    root: Path, number: int, backup: dict[str, bytes] | None = None, registry: bytes | None = None
) -> Path:
    profile = root / NAME.format(number)
    (profile / "user" / "backup").mkdir(parents=True)
    for name, data in (backup or {}).items():
        (profile / "user" / "backup" / name).write_bytes(data)
    if registry is not None:
        (profile / "user" / "registrymodifications.xcu").write_bytes(registry)
    return profile


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return ensure_private_directory(tmp_path / "editor-profiles")


def test_a_profile_with_backup_files_is_preserved_not_deleted(root: Path) -> None:
    """TEST-REC-01"""
    profile = make_profile(root, 1, {"letter.docx": b"unsaved work", "हिंदी.odt": "पाठ".encode()})
    assert remove_unused_profiles(root) == 0
    kept = recovery_root_for(root) / profile.name
    assert not profile.exists() and (kept / "user" / "backup" / "letter.docx").read_bytes() == b"unsaved work"
    assert (kept / "user" / "backup" / "हिंदी.odt").read_bytes() == "पाठ".encode()


def test_a_recovery_list_in_the_settings_also_counts(root: Path) -> None:
    """TEST-REC-02"""
    item = b'<item oor:path="/org.openoffice.Office.Recovery/RecoveryList"><node oor:name="doc0"/></item>'
    profile = make_profile(root, 2, registry=b"<oor:items>" + item + b"</oor:items>")
    remove_unused_profiles(root)
    assert (recovery_root_for(root) / profile.name).is_dir() and not profile.exists()


def test_an_ordinary_empty_profile_is_still_deleted(root: Path) -> None:
    """TEST-REC-03: no accumulation of profiles that hold nothing."""
    profile = make_profile(root, 3, registry=b"<oor:items/>")
    assert remove_unused_profiles(root) == 1
    assert not profile.exists() and not recovery_root_for(root).exists()


def test_backups_of_completed_saves_are_not_recovery_data(root: Path) -> None:
    """TEST-REC-07: measured 2026-12-07: every ordinary save leaves `<name>.bak` in the profile."""
    profile = make_profile(root, 7, {"letter.docx.bak": b"previous version"}, registry=b"<oor:items/>")
    assert remove_unused_profiles(root) == 1
    assert not profile.exists() and not recovery_root_for(root).exists()


def test_a_running_editors_profile_is_never_moved(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-REC-04"""
    profile = make_profile(root, 4, {"live.docx": b"open right now"})
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])  # noqa: S603
    monkeypatch.setattr(editor, "_editors", [(sleeper, profile)])
    try:
        assert remove_unused_profiles(root) == 0
        assert (profile / "user" / "backup" / "live.docx").read_bytes() == b"open right now"
    finally:
        sleeper.kill()
        sleeper.wait()


def test_if_it_cannot_be_preserved_it_is_kept_where_it_is(root: Path) -> None:
    """TEST-REC-05: fail safe. A file where the recovery folder should be blocks preserving; nothing is deleted."""
    profile = make_profile(root, 5, {"letter.docx": b"unsaved work"})
    recovery_root_for(root).write_bytes(b"in the way")
    assert remove_unused_profiles(root) == 0
    assert (profile / "user" / "backup" / "letter.docx").read_bytes() == b"unsaved work"


def test_preserved_sets_are_bounded_oldest_first(root: Path) -> None:
    """TEST-REC-06: recovery material cannot fill the disk. Age is the time of preservation, not of the launch."""
    for number in range(MAX_PRESERVED_PROFILES + 3):
        profile = make_profile(root, number + 10, {"d.docx": b"x"})
        # An old launch time must not make the NEWEST preserved set look old (review M7).
        os.utime(profile, (1_000_000, 1_000_000))
        remove_unused_profiles(root)
        time.sleep(0.02)
    kept = sorted(entry.name for entry in recovery_root_for(root).iterdir())
    assert len(kept) == MAX_PRESERVED_PROFILES
    assert NAME.format(10) not in kept and NAME.format(MAX_PRESERVED_PROFILES + 12) in kept


def test_the_size_bound_applies_but_the_newest_set_is_never_removed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-REC-07 (review M7): one set larger than the whole bound is kept; older ones make way for it."""
    monkeypatch.setattr(editor, "MAX_PRESERVED_BYTES", 3000)
    for number in range(3):
        make_profile(root, number + 40, {"big.docx": bytes(1500)})
        remove_unused_profiles(root)
        time.sleep(0.02)
    assert len(list(recovery_root_for(root).iterdir())) == 2
    make_profile(root, 90, {"huge.docx": bytes(10_000)})
    remove_unused_profiles(root)
    kept = [entry.name for entry in recovery_root_for(root).iterdir()]
    assert kept == [NAME.format(90)], "the newest set, larger than the bound, was kept alone"
    assert (recovery_root_for(root) / NAME.format(90) / "user" / "backup" / "huge.docx").stat().st_size == 10_000


def test_sets_older_than_the_age_limit_are_removed_but_the_newest_stays(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-REC-10: copies of documents are not kept for ever."""
    make_profile(root, 91, {"a.docx": b"x"})
    remove_unused_profiles(root)
    old = recovery_root_for(root) / NAME.format(91)
    long_ago = time.time() - (editor.MAX_PRESERVED_DAYS + 5) * 86400
    os.utime(old, (long_ago, long_ago))
    make_profile(root, 92, {"b.docx": b"y"})
    remove_unused_profiles(root)
    assert [e.name for e in recovery_root_for(root).iterdir()] == [NAME.format(92)]
    os.utime(recovery_root_for(root) / NAME.format(92), (long_ago, long_ago))
    make_profile(root, 93, {"c.docx": b"z"})
    monkeypatch.setattr(editor, "MAX_PRESERVED_DAYS", 30)
    remove_unused_profiles(root)
    assert NAME.format(93) in [e.name for e in recovery_root_for(root).iterdir()]


def test_a_linked_backup_folder_is_not_followed(root: Path, tmp_path: Path) -> None:
    """TEST-REC-08: a link named backup is not a recovery signal, and what it points to is never touched."""
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "keep.txt").write_bytes(b"not ours")
    profile = root / NAME.format(60)
    (profile / "user").mkdir(parents=True)
    try:
        (profile / "user" / "backup").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("NOT RUN: symbolic links need Developer Mode")
    assert remove_unused_profiles(root) == 1
    assert (target / "keep.txt").read_bytes() == b"not ours" and not profile.exists()


def test_the_preserved_folder_is_private_and_only_our_names_are_touched(root: Path) -> None:
    """TEST-REC-09"""
    make_profile(root, 70, {"a.docx": b"x"})
    (root / "editor-notes").mkdir()
    (root / "keep").mkdir()
    remove_unused_profiles(root)
    assert sorted(item.name for item in root.iterdir()) == ["editor-notes", "keep"]
    # ensure_private_directory verifies owner and access list; asking again must succeed.
    ensure_private_directory(recovery_root_for(root))
