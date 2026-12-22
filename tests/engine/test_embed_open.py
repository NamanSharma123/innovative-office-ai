"""TEST-EMB-70..82: opening an existing file in the embedded window, through the whole gate (ADR 0003).
The validator and the private-copy store are the real ones, run in this process; the editor is a fake, so no
LibreOffice starts here. The real behaviour in the installed window is NOT covered by these tests.
`OPENING_USER_FILES_ENABLED` stays False: the tests switch it on an instance of the fake service only, with
documents they generate themselves."""

import hashlib
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import pytest
from link_fixtures import FIXTURES
from test_embed_multidoc import REGION, FakeSession, wait_ready

from core import memory_budget
from engine import service as service_module
from engine.embed import manager as module
from engine.workcopy import WorkCopies


class OpenedSession(FakeSession):
    def __init__(self) -> None:
        super().__init__()
        self.existing: Path | None = None
        self.expected = ""

    def open_untitled(self, kind: str, region: Any = None, *, existing: Path | None = None,
                      expected_sha256: str = "") -> Any:
        self.existing, self.expected = existing, expected_sha256
        return super().open_untitled(kind, region)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_docx(folder: Path, name: str = "letter.docx", text: str = "synthetic original") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    document = docx.Document()
    document.add_paragraph(text)
    path = folder / name
    document.save(str(path))
    return path


def build(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, enabled: bool = True, protected: bool = True) -> Any:
    copies = WorkCopies(tmp_path / "workcopies", isolated=False)
    service = SimpleNamespace(
        engine=SimpleNamespace(state="available", program="soffice"),
        network_protection=lambda: SimpleNamespace(protected=protected),
        workcopies=copies, opening_enabled=enabled,
    )
    monkeypatch.setattr(memory_budget, "fits", lambda need, now: True)
    monkeypatch.setattr(module, "POLL_SECONDS", 3600)
    # The documents these tests choose live in a pytest folder, which the path rules accept only if it is a plain local
    # folder; the real path check is kept.
    editors = module.EmbeddedEditors(service, lambda: None)  # type: ignore[arg-type]
    made: list[OpenedSession] = []

    def new() -> OpenedSession:
        made.append(OpenedSession())
        return made[-1]

    monkeypatch.setattr(editors, "_new_session", new)
    return editors, made, copies


def test_the_switch_stays_off_in_the_product_and_nothing_is_read_while_it_is_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-70"""
    assert service_module.OPENING_USER_FILES_ENABLED is False
    editors, made, copies = build(monkeypatch, tmp_path, enabled=False)
    original = make_docx(tmp_path / "user")
    with pytest.raises(module.EditorRefused) as refusal:
        editors.open_file(original, REGION)
    assert refusal.value.code == "opening_disabled"
    assert made == [] and copies.session_ids() == []


def test_open_refused_without_verified_network_protection(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-EMB-71"""
    editors, made, copies = build(monkeypatch, tmp_path, protected=False)
    with pytest.raises(module.EditorRefused) as refusal:
        editors.open_file(make_docx(tmp_path / "user"), REGION)
    assert refusal.value.code == "network_protection_missing" and made == [] and copies.session_ids() == []


def test_a_good_file_opens_a_private_copy_with_its_identity_recorded_and_the_original_untouched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-72"""
    editors, made, copies = build(monkeypatch, tmp_path)
    original = make_docx(tmp_path / "user")
    before = (sha(original), original.stat().st_mtime_ns)
    identifier = editors.open_file(original, REGION)
    wait_ready(editors, identifier)
    session = made[0]
    assert session.existing is not None and session.existing != original
    assert copies.root in session.existing.parents  # the private copy, never the person's file
    assert session.expected == before[0] == sha(session.existing)  # the bytes that were checked are the bytes opened
    slot = editors._slots[identifier]
    assert slot.destination == original and slot.digest == before[0] and slot.workcopy
    assert editors.status()["documents"][0]["title"] == "letter.docx"
    assert (sha(original), original.stat().st_mtime_ns) == before


def test_the_same_file_is_one_tab(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-EMB-73"""
    editors, made, _ = build(monkeypatch, tmp_path)
    original = make_docx(tmp_path / "user")
    first = editors.open_file(original, REGION)
    wait_ready(editors, first)
    again = editors.open_file(original, REGION)
    assert again == first and len(made) == 1 and len(editors.status()["documents"]) == 1


def test_two_different_existing_files_are_two_tabs_each_with_its_own_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-74"""
    editors, made, copies = build(monkeypatch, tmp_path)
    a = editors.open_file(make_docx(tmp_path / "user", "a.docx", "one"), REGION)
    wait_ready(editors, a)
    b = editors.open_file(make_docx(tmp_path / "user", "b.docx", "two"), REGION)
    wait_ready(editors, b)
    assert a != b and len(copies.session_ids()) == 2 and made[0].existing != made[1].existing
    assert [t["title"] for t in editors.status()["documents"]] == ["a.docx", "b.docx"]


HOSTILE = sorted(n for n, (kind, _) in FIXTURES.items() if kind in ("writer", "sheets", "slides"))


@pytest.mark.parametrize("name", HOSTILE)
def test_every_external_content_fixture_is_refused_before_any_editor_starts(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-75: hostile or linking documents never reach an editor, and leave no private copy behind."""
    editors, made, copies = build(monkeypatch, tmp_path)
    _, build_fixture = FIXTURES[name]
    (tmp_path / "hostile").mkdir()
    path = build_fixture(tmp_path / "hostile", "http://192.0.2.1/canary")
    with pytest.raises((module.DocumentRefused, module.EditorProblem)) as refusal:
        editors.open_file(path, REGION)
    if isinstance(refusal.value, module.EditorProblem):
        assert path.suffix.lower() not in module.OPEN_SUFFIXES  # the only legitimate reason to stop earlier
    assert made == [] and copies.session_ids() == [] and editors.status()["documents"] == []


OTHER = ["note.txt", "letter.rtf", "page.html", "sheet.csv", "old.doc", "macro.docm", "macro.xlsm"]


@pytest.mark.parametrize("name", OTHER)
def test_other_formats_and_macro_types_are_refused_for_now(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-76: only DOCX, XLSX and PPTX in this release; macro-enabled types and legacy formats are refused."""
    editors, made, copies = build(monkeypatch, tmp_path)
    folder = tmp_path / "user"
    folder.mkdir()
    path = folder / name
    path.write_bytes(b"not a real document")
    with pytest.raises((module.DocumentRefused, module.EditorProblem)):
        editors.open_file(path, REGION)
    assert made == [] and copies.session_ids() == []


def test_a_document_that_carries_a_macro_project_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-EMB-77: a .docx that smuggles a VBA project is not opened (macros never run and are not kept)."""
    editors, made, copies = build(monkeypatch, tmp_path)
    clean = make_docx(tmp_path / "user")
    tainted = tmp_path / "user" / "tainted.docx"
    with zipfile.ZipFile(clean) as source, zipfile.ZipFile(tainted, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr("word/vbaProject.bin", b"\xd0\xcf\x11\xe0 synthetic macro project")
    with pytest.raises((module.DocumentRefused, module.EditorProblem)):
        editors.open_file(tainted, REGION)
    assert made == [] and copies.session_ids() == []


def test_a_malformed_file_with_a_good_name_is_refused_with_plain_reasons(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-78"""
    editors, made, copies = build(monkeypatch, tmp_path)
    folder = tmp_path / "user"
    folder.mkdir()
    broken = folder / "broken.docx"
    broken.write_bytes(b"PK\x03\x04 this is not a zip")
    with pytest.raises(module.DocumentRefused) as refusal:
        editors.open_file(broken, REGION)
    assert refusal.value.reasons and all(isinstance(reason, str) for reason in refusal.value.reasons)
    assert made == [] and copies.session_ids() == []


def test_a_missing_file_or_a_folder_or_a_relative_path_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-79"""
    editors, made, copies = build(monkeypatch, tmp_path)
    for bad in (tmp_path / "nothing.docx", tmp_path, Path("relative.docx"), Path()):
        with pytest.raises(module.EditorProblem):
            editors.open_file(bad, REGION)
    assert made == [] and copies.session_ids() == []


def test_a_file_that_changed_outside_is_noticed_and_never_overwritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-80: the digest taken at open is what Save compares with."""
    editors, _, _ = build(monkeypatch, tmp_path)
    original = make_docx(tmp_path / "user")
    identifier = editors.open_file(original, REGION)
    wait_ready(editors, identifier)
    slot = editors._slots[identifier]
    assert editors._unchanged(original, slot.digest)
    time.sleep(0.01)
    other = make_docx(tmp_path / "other", text="somebody else edited this")
    original.write_bytes(other.read_bytes())
    assert not editors._unchanged(original, slot.digest)


def test_saving_an_opened_document_checks_what_the_editor_wrote_and_refuses_an_unsafe_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-81"""
    editors, made, _ = build(monkeypatch, tmp_path)
    original = make_docx(tmp_path / "user")
    identifier = editors.open_file(original, REGION)
    wait_ready(editors, identifier)
    session = made[0]
    session.folder = tmp_path / "session"
    session.working = session.folder / "working"  # type: ignore[misc]
    session.working.mkdir(parents=True)
    (session.working / "document.docx").write_bytes(b"what the editor wrote")
    session.agent.verify_running = lambda: None
    monkeypatch.setattr(module, "validate_isolated", lambda *a, **k: SimpleNamespace(accepted=False))
    before = sha(original)
    with pytest.raises(module.EditorProblem) as problem:
        editors.save(None)
    assert problem.value.code == "save_refused"
    assert sha(original) == before  # nothing was put in place


def test_closing_an_opened_document_removes_its_private_copy_but_shutdown_keeps_it_for_recovery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-EMB-82"""
    editors, _, copies = build(monkeypatch, tmp_path)
    a = editors.open_file(make_docx(tmp_path / "user", "a.docx"), REGION)
    wait_ready(editors, a)
    b = editors.open_file(make_docx(tmp_path / "user", "b.docx"), REGION)
    wait_ready(editors, b)
    editors.close(True, a)
    assert len(copies.session_ids()) == 1
    editors.shutdown()
    assert len(copies.session_ids()) == 1  # recovery data of the document that was still open
