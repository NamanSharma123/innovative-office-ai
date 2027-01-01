"""Private working copies and safe save-back (TEST-WC-*). Synthetic documents in temporary folders only.

Most tests validate in-process for speed; one runs the isolated worker. The macro cases use real LibreOffice-written
ODF documents (skipped, NOT RUN, without LibreOffice).
"""

import hashlib
import os
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import docx
import pytest
from link_fixtures import FIXTURES
from test_validator import modified
from test_validator_macros import macro_files  # noqa: F401 - a fixture

from core.private_dirs import ensure_private_directory
from engine import workcopy
from engine.validator import Limits
from engine.workcopy import MAX_SESSIONS, SessionError, SessionRejected, WorkCopies


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def copies(tmp_path: Path) -> WorkCopies:
    return WorkCopies(tmp_path / "workcopies", isolated=False)


def make_document(folder: Path, name: str = "letter.docx", text: str = "original text") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    document = docx.Document()
    document.add_paragraph(text)
    path = folder / name
    document.save(str(path))
    return path


def edit(copy: Path, text: str = "edited text") -> None:
    """What LibreOffice does when the user saves: the copy's bytes change."""
    document = docx.Document(str(copy))
    document.add_paragraph(text)
    document.save(str(copy))


def code_of(action: Any) -> str:
    with pytest.raises(SessionError) as caught:
        action()
    return caught.value.code


# --- opening --------------------------------------------------------------------------------------------------------

def test_open_makes_a_private_copy_and_leaves_the_original_alone(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-01"""
    original = make_document(tmp_path / "user")
    before = (sha(original), original.stat().st_mtime_ns)
    session = copies.open(original)
    copy = copies.copy_path(session)
    assert copy != original and copy.parent.parent.parent == copies.root and sha(copy) == sha(original)
    assert (sha(original), original.stat().st_mtime_ns) == before
    summary = copies.summary(session)
    assert summary.state == "clean" and summary.original == "unchanged" and not summary.copy_modified
    assert copies.original_path(session) == original and copies.copy_sha256(session) == sha(original)


def test_a_hostile_document_never_becomes_a_session(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-02"""
    hostile = FIXTURES["pptx-image"][1](ensure_private_directory(tmp_path / "h"), "http://192.0.2.1:9/x")
    before = sha(hostile)
    with pytest.raises(SessionRejected) as rejected:
        copies.open(hostile)
    assert rejected.value.result.reasons() and list(copies.root.iterdir()) == [] and sha(hostile) == before


def test_an_oversized_file_is_refused_and_leaves_nothing(tmp_path: Path) -> None:
    """TEST-WC-03"""
    small = WorkCopies(tmp_path / "w", Limits(file_bytes=200), isolated=False)
    original = make_document(tmp_path / "user")
    with pytest.raises(SessionRejected):
        small.open(original)
    assert list(small.root.iterdir()) == []


def test_a_file_that_changes_while_it_is_copied_is_refused(
    copies: WorkCopies, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-WC-04: the original's size and time are read before and after the single pass."""
    original = make_document(tmp_path / "user")
    real = os.fsync
    calls: list[int] = []

    def changing(descriptor: int) -> None:
        if not calls:
            with original.open("ab") as handle:
                handle.write(b"appended by someone else")
        calls.append(1)
        real(descriptor)

    monkeypatch.setattr(workcopy.os, "fsync", changing)
    assert code_of(lambda: copies.open(original)) == "original_changed_while_copying"
    assert list(copies.root.iterdir()) == []


def test_the_isolated_checker_is_used_when_asked(tmp_path: Path) -> None:
    """TEST-WC-05"""
    isolated = WorkCopies(tmp_path / "w", isolated=True)
    session = isolated.open(make_document(tmp_path / "user"))
    assert isolated.summary(session).state == "clean"


def test_invalid_or_foreign_session_ids_are_unknown(copies: WorkCopies) -> None:
    """TEST-WC-06"""
    for bad in ("../x", "session-xyz", "session-" + "g" * 32, "", "C:/Windows"):
        assert code_of(lambda bad=bad: copies.summary(bad)) == "unknown_session", bad


def test_the_number_of_sessions_is_bounded(tmp_path: Path) -> None:
    """TEST-WC-07"""
    bounded = WorkCopies(tmp_path / "w", isolated=False)
    original = make_document(tmp_path / "user")
    for _ in range(MAX_SESSIONS):
        bounded.open(original)
    assert code_of(lambda: bounded.open(original)) == "too_many_sessions"


# --- save back -----------------------------------------------------------------------------------------------------

def test_save_back_replaces_the_original_atomically_and_keeps_a_backup(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-10"""
    original = make_document(tmp_path / "user")
    first = original.read_bytes()
    session = copies.open(original)
    edit(copies.copy_path(session))
    assert copies.summary(session).state == "edited"
    assert copies.save_back(session) == "saved"
    assert sha(original) == sha(copies.copy_path(session)) and original.read_bytes() != first
    assert list(original.parent.glob(".ioai-*")) == [], "no partial file is left beside the original"
    backups = list((copies.root / session / "backups").iterdir())
    assert len(backups) == 1 and backups[0].read_bytes() == first
    summary = copies.summary(session)
    assert summary.state == "clean" and summary.saved_back_at
    assert copies.save_back(session) == "nothing_to_save"


def test_saving_without_changes_does_nothing(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-11"""
    original = make_document(tmp_path / "user")
    stamp = original.stat().st_mtime_ns
    session = copies.open(original)
    assert copies.save_back(session) == "nothing_to_save" and original.stat().st_mtime_ns == stamp


def test_an_externally_modified_original_is_a_conflict_and_is_not_overwritten(
    copies: WorkCopies, tmp_path: Path
) -> None:
    """TEST-WC-12"""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    make_document(tmp_path / "user", text="someone else changed this")
    theirs = original.read_bytes()
    assert copies.summary(session).state == "conflict"
    assert code_of(lambda: copies.save_back(session)) == "original_changed"
    assert original.read_bytes() == theirs, "nothing was written"
    assert not (copies.root / session / "backups").exists() or list((copies.root / session / "backups").iterdir()) == []


def test_replacing_a_modified_original_needs_the_explicit_choice_and_keeps_their_version(
    copies: WorkCopies, tmp_path: Path
) -> None:
    """TEST-WC-13"""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    make_document(tmp_path / "user", text="someone else changed this")
    theirs = original.read_bytes()
    assert copies.save_back(session, replace_modified_original=True) == "saved"
    assert sha(original) == sha(copies.copy_path(session))
    kept = [b for b in (copies.root / session / "backups").iterdir() if "modified-" in b.name]
    assert len(kept) == 1 and kept[0].read_bytes() == theirs


def test_a_removed_original_cannot_be_saved_back_but_save_as_works(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-14"""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    original.unlink()
    assert copies.summary(session).state == "original_missing"
    assert code_of(lambda: copies.save_back(session)) == "original_missing"
    target = tmp_path / "user" / "recovered.docx"
    assert copies.save_as(session, target) == target and sha(target) == sha(copies.copy_path(session))


def test_save_as_never_replaces_and_only_accepts_the_same_type(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-15"""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    existing = make_document(tmp_path / "user", "other.docx", "do not replace")
    before = existing.read_bytes()
    assert code_of(lambda: copies.save_as(session, existing)) == "target_exists"
    assert existing.read_bytes() == before
    assert code_of(lambda: copies.save_as(session, tmp_path / "user" / "x.xlsx")) == "save_location_refused"
    assert code_of(lambda: copies.save_as(session, tmp_path / "nowhere" / "x.docx")) == "save_location_refused"
    assert list((tmp_path / "user").glob(".ioai-*")) == []


def test_an_edited_copy_that_is_no_longer_acceptable_is_not_saved_back(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-16: the edited bytes are checked again; a hostile result never reaches the original."""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    before = original.read_bytes()
    hostile = FIXTURES["docx-attached-template"][1](ensure_private_directory(tmp_path / "h"), "http://192.0.2.1:9/x")
    copies.copy_path(session).write_bytes(hostile.read_bytes())
    with pytest.raises(SessionRejected):
        copies.save_back(session)
    assert original.read_bytes() == before


def test_bytes_that_change_between_the_check_and_the_write_are_refused(
    copies: WorkCopies, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-WC-17: the hash that was validated must be the hash that is written."""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    before = original.read_bytes()
    real = copies._check_edited_copy

    def check_then_change(session_id: str, data: dict[str, Any]) -> Any:
        result = real(session_id, data)
        with copies.copy_path(session_id).open("ab") as handle:
            handle.write(b"edited again after the check")
        return result

    monkeypatch.setattr(copies, "_check_edited_copy", check_then_change)
    assert code_of(lambda: copies.save_back(session)) == "copy_changed"
    assert original.read_bytes() == before and list(original.parent.glob(".ioai-*")) == []


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: only Windows keeps others from replacing an open file")
def test_an_original_held_open_by_another_program_is_reported_and_left_alone(
    copies: WorkCopies, tmp_path: Path
) -> None:
    """TEST-WC-18"""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    before = original.read_bytes()
    with original.open("rb"):
        assert code_of(lambda: copies.save_back(session)) == "original_locked"
    assert original.read_bytes() == before and list(original.parent.glob(".ioai-*")) == []


# --- recovery, discard, cleanup ---------------------------------------------------------------------------------------

def test_unsaved_changes_survive_a_restart_and_are_found_again(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-20: recovery of a working copy: a new object over the same folder sees the edits."""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session), "unsaved work that must not be lost")
    restarted = WorkCopies(copies.root, isolated=False)
    found = restarted.list()
    assert [(s.id, s.state, s.name) for s in found] == [(session, "edited", "letter.docx")]
    assert restarted.save_back(session) == "saved"
    assert docx.Document(str(original)).paragraphs[-1].text == "unsaved work that must not be lost"


def test_discard_needs_explicit_confirmation_and_a_closed_editor(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-21"""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    assert code_of(lambda: copies.discard(session, confirm=False)) == "confirmation_required"
    assert code_of(lambda: copies.discard(session, confirm="yes")) == "confirmation_required"  # type: ignore[arg-type]
    lock = copies.copy_path(session).parent / ".~lock.letter.docx#"
    lock.write_text("held by a running editor")
    assert copies.summary(session).editor_open
    assert code_of(lambda: copies.discard(session, confirm=True)) == "editor_open"
    lock.chmod(0o666)
    lock.unlink()
    copies.discard(session, confirm=True)
    assert not (copies.root / session).exists() and original.exists()


def test_only_old_clean_sessions_are_pruned(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-22: a session with edits is recovery data and is never removed by cleanup."""
    original = make_document(tmp_path / "user")
    clean, edited = copies.open(original), copies.open(original)
    edit(copies.copy_path(edited))
    old = time.time() - 3 * 24 * 3600
    for session in (clean, edited):
        os.utime(copies.root / session, (old, old))
    assert copies.prune_clean() == 1
    assert [s.id for s in copies.list()] == [edited]


# --- macros ---------------------------------------------------------------------------------------------------------

def test_macros_must_be_byte_identical_to_be_saved_back(macro_files: Path, copies: WorkCopies, tmp_path: Path) -> None:  # noqa: F811
    """TEST-WC-30 (addendum 001): never silently remove, change or add macros."""
    original = ensure_private_directory(tmp_path / "user") / "book.ods"
    original.write_bytes((macro_files / "macro.ods").read_bytes())
    session = copies.open(original)
    summary = copies.summary(session)
    assert summary.macros_bearing and summary.macro_parts >= 1
    copy = copies.copy_path(session)

    def rewrite(**changes: Any) -> None:
        pristine = (macro_files / "macro.ods").read_bytes()
        copy.write_bytes(pristine)
        with zipfile.ZipFile(copy) as archive:
            content = archive.read("content.xml").decode()
        changed = content.replace("<office:body", "<!--x--><office:body")
        edited = modified(copy, copy.with_suffix(".new"), replace={"content.xml": changed}, **changes)
        copy.write_bytes(edited.read_bytes())
        edited.unlink()

    rewrite()  # an ordinary edit, macro parts untouched
    assert copies.save_back(session) == "saved"

    other = copies.open(original)
    copy2 = copies.copy_path(other)
    with zipfile.ZipFile(copy2) as archive:
        names = [n for n in archive.namelist() if n.startswith("Basic/")]
    stripped = copy2.with_suffix(".stripped")
    with zipfile.ZipFile(copy2) as source, zipfile.ZipFile(stripped, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            if info.filename not in names and not info.filename.startswith("Basic"):
                target.writestr(info, source.read(info.filename))
    copy2.write_bytes(stripped.read_bytes())
    before = original.read_bytes()
    assert code_of(lambda: copies.save_back(other)) == "macros_would_change"
    assert original.read_bytes() == before, "the macros were not dropped from the user's file"


def test_adding_a_macro_to_a_macro_free_document_is_refused_on_save_back(
    macro_files: Path, copies: WorkCopies, tmp_path: Path  # noqa: F811
) -> None:
    """TEST-WC-31"""
    original = ensure_private_directory(tmp_path / "user") / "plain.ods"
    plain = macro_files / "macro.ods"
    with zipfile.ZipFile(plain) as source, zipfile.ZipFile(original, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            if not info.filename.startswith("Basic"):
                target.writestr(info, source.read(info.filename))
    session = copies.open(original)
    assert not copies.summary(session).macros_bearing
    copies.copy_path(session).write_bytes(plain.read_bytes())
    assert code_of(lambda: copies.save_back(session)) == "macros_would_change"


def test_a_version_saved_by_someone_else_during_the_save_is_not_replaced(
    copies: WorkCopies, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-WC-18 (review 4, NEW-4): what is replaced must be exactly what was backed up."""
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    make_document(tmp_path / "user", text="their first change")
    real = workcopy._hash_file
    calls = {"n": 0}

    def hash_then_they_save_again(path: Path) -> str:
        value = real(path)
        calls["n"] += 1
        if path.parent.name == "backups" and calls["n"] >= 1:
            make_document(tmp_path / "user", text="their second change, saved during our save")
        return value

    monkeypatch.setattr(workcopy, "_hash_file", hash_then_they_save_again)
    code = code_of(lambda: copies.save_back(session, replace_modified_original=True))
    assert code == "original_changed"
    assert "their second change" in docx.Document(str(original)).paragraphs[-1].text
    assert list(original.parent.glob(".ioai-*")) == []


def test_a_manifest_that_points_the_write_elsewhere_is_refused(copies: WorkCopies, tmp_path: Path) -> None:
    """TEST-WC-19 (review 4, NEW-6): the recorded original path is validated again at save time."""
    import json
    original = make_document(tmp_path / "user")
    session = copies.open(original)
    edit(copies.copy_path(session))
    manifest = copies.root / session / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["original"]["path"] = str(tmp_path / "user" / ".." / "user" / "letter.docx")
    manifest.write_text(json.dumps(data), encoding="utf-8")
    assert code_of(lambda: copies.save_back(session)) == "original_changed"
    assert list((tmp_path / "user").glob(".ioai-*")) == []


def test_listing_sessions_without_a_work_copy_folder_is_empty_not_an_error(tmp_path: Path) -> None:
    """TEST-WC-20: found by the browser test (a 500 from the sessions list when the folder did not exist yet)."""
    missing = WorkCopies(tmp_path / "not-created", isolated=False)
    assert missing.session_ids() == [] and missing.list() == []
