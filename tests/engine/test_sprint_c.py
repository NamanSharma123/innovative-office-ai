"""Restoring recovered work and editing Basic macro text (TEST-RCV-*, TEST-MSRC-*). Synthetic files only."""

import os
import subprocess
import threading
import time
import zipfile
from pathlib import Path

import pytest
from test_engine_real import ENGINE, fixture
from test_validator_macros import macro_files  # noqa: F401 - a fixture

from core.private_dirs import ensure_private_directory
from engine import macro_source, profile_template, recovery
from engine.adapter import create_blank_document
from engine.editor import recovery_root_for
from engine.profile import SETTINGS
from engine.validator import validate_file
from engine.workcopy import SessionError, WorkCopies

SET = "editor-" + "1" * 32
needs_engine = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")


@pytest.fixture
def profiles(tmp_path: Path) -> Path:
    root = ensure_private_directory(tmp_path / "editor-profiles")
    backup = recovery_root_for(root) / SET / "user" / "backup"
    backup.mkdir(parents=True)
    (backup / "पत्र.odt_0.odt").write_bytes(b"unsaved work")
    (backup / "notes.exe").write_bytes(b"not a document")
    return root


def code_of(error: type[Exception], action: object) -> str:
    with pytest.raises(error) as caught:
        action()  # type: ignore[operator]
    return str(caught.value.code)  # type: ignore[attr-defined]


def test_only_documents_are_listed_and_one_is_saved_as_a_new_file(profiles: Path, tmp_path: Path) -> None:
    """TEST-RCV-01: the recovery file stays; an existing file is never replaced."""
    items = recovery.list_items(profiles)
    assert [(item.set_id, item.name, item.size) for item in items] == [(SET, "पत्र.odt_0.odt", 12)]
    target = tmp_path / "बचाया.odt"
    written = recovery.export(profiles, SET, items[0].name, target)
    assert written.read_bytes() == b"unsaved work" and recovery.list_items(profiles)
    target.write_bytes(b"someone else's file")
    assert code_of(recovery.RecoveryError, lambda: recovery.export(profiles, SET, items[0].name, target)) == (
        "target_exists"
    )
    assert target.read_bytes() == b"someone else's file"


@pytest.mark.parametrize(("set_id", "name"), [
    (SET, "..\\..\\registrymodifications.xcu"), (SET, "notes.exe"), (SET, "../backup/पत्र.odt_0.odt"),
    ("..", "पत्र.odt_0.odt"), ("editor-" + "2" * 32, "पत्र.odt_0.odt"),
])
def test_a_name_from_the_page_never_builds_a_path(profiles: Path, set_id: str, name: str) -> None:
    """TEST-RCV-02"""
    assert code_of(recovery.RecoveryError, lambda: recovery.find(profiles, set_id, name)) == "unknown_recovery"


@pytest.mark.skipif(os.name != "nt", reason="NOT RUN: Windows junctions")
def test_a_junction_in_place_of_the_backup_folder_is_not_followed(profiles: Path, tmp_path: Path) -> None:
    """TEST-RCV-03"""
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "secret.odt").write_bytes(b"secret")
    other = recovery_root_for(profiles) / ("editor-" + "3" * 32) / "user"
    other.mkdir(parents=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(other / "backup"), str(outside)], check=True,  # noqa: S603, S607
                   capture_output=True)
    assert "secret.odt" not in {item.name for item in recovery.list_items(profiles)}


def test_discarding_needs_confirmation(profiles: Path) -> None:
    """TEST-RCV-04"""
    assert code_of(recovery.RecoveryError, lambda: recovery.discard(profiles, SET, confirm=False)) == (
        "confirmation_required"
    )
    assert recovery.list_items(profiles)
    recovery.discard(profiles, SET, confirm=True)
    assert recovery.list_items(profiles) == []


# --- macro text ------------------------------------------------------------------------------------------------------

NEW = 'Sub नया\n  x = "<&>" \' आरेख\nEnd Sub\n'


@needs_engine
@pytest.mark.parametrize("suffix", ["odt", "ods", "odp"])
def test_editing_and_adding_modules_keeps_a_package_libreoffice_reads(
    macro_files: Path, tmp_path: Path, suffix: str  # noqa: F811
) -> None:
    """TEST-MSRC-01: LibreOffice itself reads back both texts; the original can only be reached through Save As."""
    original = tmp_path / f"book.{suffix}"
    original.write_bytes((macro_files / f"macro.{suffix}").read_bytes())
    before = original.read_bytes()
    copies = WorkCopies(tmp_path / "workcopies", isolated=False)
    session = copies.open(original)
    copy = copies.copy_path(session)
    assert macro_source.list_modules(copy) == [("Standard", "Module1")]
    changed = macro_source.read_module(copy, "Standard", "Module1") + "\n' changed\n"
    macro_source.write_module(copy, "Standard", "Module1", changed, create=False)
    macro_source.write_module(copy, "Standard", "Module2", NEW, create=True)
    result = validate_file(copy, allow_macros=True)
    assert result.accepted, result.findings
    found = fixture(ensure_private_directory(tmp_path / "w"), "read_modules", SETTINGS, path=str(copy))
    assert found["Module1"] == changed and found["Module2"] == NEW
    with pytest.raises(SessionError) as refused:
        copies.save_back(session)
    assert refused.value.code == "macros_would_change" and original.read_bytes() == before
    saved = copies.save_as(session, tmp_path / f"with-macro.{suffix}")
    assert macro_source.read_module(saved, "Standard", "Module2") == NEW


@needs_engine
def test_a_first_module_can_be_added_to_a_document_without_macros(tmp_path: Path) -> None:
    """TEST-MSRC-02"""
    work = ensure_private_directory(tmp_path / "w")
    fixture(work, "make_odf_documents", SETTINGS, folder=str(work), text="synthetic")
    plain = work / "real.odt"
    assert macro_source.list_modules(plain) == []
    macro_source.write_module(plain, "Standard", "Module1", NEW, create=True)
    assert validate_file(plain, allow_macros=True).accepted
    assert fixture(work, "read_modules", SETTINGS, path=str(plain))["Module1"] == NEW


def package(path: Path, module: bytes) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("Basic/Standard/Module1.xml", module)
    return path


def test_entity_declarations_and_unsafe_input_are_refused_and_nothing_changes(tmp_path: Path) -> None:
    """TEST-MSRC-03"""
    hostile = package(tmp_path / "h.odt", b'<!DOCTYPE m [<!ENTITY a "aaaa">]><m>&a;</m>')
    assert code_of(macro_source.MacroSourceError, lambda: macro_source.read_module(hostile, "Standard", "Module1")) == (
        "macro_source_unreadable"
    )
    plain = package(tmp_path / "p.odt", b"<m>x</m>")
    before = plain.read_bytes()
    cases = [
        ("Standard", "../evil", "x", True, "macro_name_invalid"),
        ("..", "Module2", "x", True, "macro_name_invalid"),
        ("Standard", "Module2", "\x00", True, "macro_source_invalid"),
        ("Standard", "Module2", "x" * 200_001, True, "macro_source_too_large"),
        ("Standard", "module1", "x", True, "macro_module_exists"),
        ("Standard", "Missing", "x", False, "macro_module_unknown"),
    ]
    for library, module, source, create, expected in cases:
        assert code_of(macro_source.MacroSourceError, lambda a=(library, module, source), c=create:
                       macro_source.write_module(plain, *a, create=c)) == expected
    assert plain.read_bytes() == before
    docm = tmp_path / "a.docm"
    docm.write_bytes(before)
    assert code_of(macro_source.MacroSourceError, lambda: macro_source.list_modules(docm)) == (
        "macro_source_unsupported"
    )


# --- profile template ------------------------------------------------------------------------------------------------

def test_the_template_keeps_no_settings_or_activity_and_never_copies_links(tmp_path: Path) -> None:
    """TEST-TPL-01"""
    used = tmp_path / "used"
    (used / "user" / "backup").mkdir(parents=True)
    (used / "user" / "backup" / "a.bak").write_bytes(b"document text")
    (used / "user" / "registrymodifications.xcu").write_bytes(b"<recent path='secret'/>")
    (used / "user" / "config.xml").write_bytes(b"<ok/>")
    root = tmp_path / "engine-template"
    profile_template.capture(root, "26.8.3.1", used)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert profile_template.seed(root, "26.8.3.1", fresh)
    assert [p.relative_to(fresh).as_posix() for p in fresh.rglob("*") if p.is_file()] == ["user/config.xml"]
    assert not profile_template.seed(root, "27.0", tmp_path / "other"), "a new engine version starts from nothing"


@pytest.mark.skipif(os.name != "nt", reason="NOT RUN: Windows junctions")
def test_a_template_holding_a_junction_is_not_used(tmp_path: Path) -> None:
    """TEST-TPL-02"""
    outside = tmp_path / "private"
    outside.mkdir()
    folder = tmp_path / "engine-template" / "v26.8"
    folder.mkdir(parents=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(folder / "user"), str(outside)], check=True,  # noqa: S603, S607
                   capture_output=True)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert not profile_template.seed(tmp_path / "engine-template", "26.8", fresh)
    assert list(fresh.iterdir()) == []


@needs_engine
def test_a_seeded_profile_creates_documents_with_the_security_settings(tmp_path: Path) -> None:
    """TEST-TPL-03: real engine; the second run is seeded and the hardened settings are present."""
    root = tmp_path / "engine-template"
    for attempt in ("first", "second"):
        work = ensure_private_directory(tmp_path / attempt)
        create_blank_document(
            ENGINE, "writer", work, "f" * 32, threading.Event(), time.monotonic() + 150, lambda _: None,
            template_root=root,
        )
    assert (root / f"v{ENGINE.version}").is_dir()
    settings = (tmp_path / "second" / "profile" / "user" / "registrymodifications.xcu").read_text(encoding="utf-8")
    assert "DisableMacrosExecution" in settings and "BlockUntrustedRefererLinks" in settings
