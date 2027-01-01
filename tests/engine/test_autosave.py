"""TEST-AUTO-01..22: autosave snapshots and crash recovery.

The store tests use real files. The manager tests use the real validator and private-copy store with a FAKE editor
session, so no LibreOffice starts here: the behaviour in the installed window is NOT covered by these tests."""

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from link_fixtures import FIXTURES
from test_embed_multidoc import REGION, wait_ready
from test_embed_open import OpenedSession, build, make_docx, sha

from engine import autosave
from engine.autosave import AutosaveError, AutosaveStore, Seal
from engine.embed import manager as module


@pytest.fixture(autouse=True)
def _recovery_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about what happens to sealed snapshots. The key of the product needs Windows data protection;
    elsewhere a fixed test key takes its place. That recovery stays closed without a key: test_recovery_trust."""
    if sys.platform != "win32":
        monkeypatch.setattr(AutosaveStore.__init__, "__defaults__", (lambda _root: Seal(bytes(range(32))),))


def dead(store: AutosaveStore) -> None:
    """Makes the session of `store` look like a process that no longer exists (as after a crash)."""
    owner = store.root / store.owner / "owner.json"
    owner.write_text(json.dumps({"pid": 4_000_000_000 % 2_147_483_647, "created": 1.0}), encoding="utf-8")


def snapshot_source(folder: Path, text: str = "unsaved words", name: str = "autosave.docx") -> Path:
    return make_docx(folder, name, text)


DOC = "doc-0123456789abcdef"


# --- the store ------------------------------------------------------------------------------------------------------

def test_a_snapshot_of_a_dead_session_is_offered_with_metadata_only(tmp_path: Path) -> None:
    """TEST-AUTO-01"""
    store = AutosaveStore(tmp_path / "store")
    source = snapshot_source(tmp_path / "work")
    digest = store.write(DOC, source, title="Letter", origin="new")
    assert digest == sha(source)
    assert store.recoverable() == []  # this session is alive: nothing to recover from it
    dead(store)
    other = AutosaveStore(tmp_path / "store")
    [item] = other.recoverable()
    assert (item.kind, item.title, item.origin, item.size) == ("writer", "Letter", "new", source.stat().st_size)
    assert set(vars(item)) == {"id", "kind", "title", "saved_at", "size", "origin", "source_name", "sha256"}
    found, path = other.get(item.id)
    assert found == item and sha(path) == digest


def test_a_newer_snapshot_replaces_the_older_and_an_interrupted_write_keeps_the_older(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-AUTO-02"""
    store = AutosaveStore(tmp_path / "store")
    first = snapshot_source(tmp_path / "work", "first")
    store.write(DOC, first, title="A", origin="new")
    second = snapshot_source(tmp_path / "work", "second", "two.docx")
    newer = store.write(DOC, second, title="A", origin="new")
    folder = store.root / store.owner / DOC
    assert sorted(p.name for p in folder.iterdir()) == ["meta.json", "snap-2.docx"]  # the first one is gone

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(autosave, "atomic_output", broken)
    with pytest.raises(OSError, match="disk full"):
        store.write(DOC, snapshot_source(tmp_path / "work", "third", "three.docx"), title="A", origin="new")
    dead(store)
    [item] = AutosaveStore(tmp_path / "store").recoverable()
    assert sha(AutosaveStore(tmp_path / "store").get(item.id)[1]) == newer  # still the complete second snapshot


@pytest.mark.parametrize("damage", ["not json", "[]", "{}", '{"version": 2}'])
def test_a_damaged_record_is_not_offered(tmp_path: Path, damage: str) -> None:
    """TEST-AUTO-03"""
    store = AutosaveStore(tmp_path / "store")
    store.write(DOC, snapshot_source(tmp_path / "work"), title="A", origin="new")
    (store.root / store.owner / DOC / "meta.json").write_text(damage, encoding="utf-8")
    dead(store)
    assert AutosaveStore(tmp_path / "store").recoverable() == []


@pytest.mark.parametrize("field, value", [
    ("file", "..\\..\\evil.docx"), ("file", "../x.docx"), ("file", "snap-1.exe"), ("file", "C:\\x.docx"),
    ("sha256", "XYZ"), ("size", -1), ("size", True), ("origin", "other"), ("size", 10**12),
])
def test_a_forged_record_is_not_believed(tmp_path: Path, field: str, value: Any) -> None:
    """TEST-AUTO-04"""
    store = AutosaveStore(tmp_path / "store")
    store.write(DOC, snapshot_source(tmp_path / "work"), title="A", origin="new")
    meta_file = store.root / store.owner / DOC / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    meta[field] = value
    meta_file.write_text(json.dumps(meta), encoding="utf-8")
    dead(store)
    assert AutosaveStore(tmp_path / "store").recoverable() == []


def test_a_changed_snapshot_is_refused_at_recovery(tmp_path: Path) -> None:
    """TEST-AUTO-05"""
    store = AutosaveStore(tmp_path / "store")
    store.write(DOC, snapshot_source(tmp_path / "work"), title="A", origin="new")
    folder = store.root / store.owner / DOC
    snapshot = next(folder.glob("snap-*.docx"))
    data = bytearray(snapshot.read_bytes())
    data[-1] ^= 0xFF  # same size, different bytes
    snapshot.write_bytes(bytes(data))
    dead(store)
    other = AutosaveStore(tmp_path / "store")
    [item] = other.recoverable()  # the size still matches, so it is listed ...
    with pytest.raises(AutosaveError) as refused:
        other.get(item.id)  # ... and refused when it is about to be used
    assert refused.value.code == "recovery_damaged"


@pytest.mark.parametrize("identifier", [
    "", "..", "../x", "o1-aaaaaaaa.doc-0123456789abcdef/../..", "o1-aaaaaaaa", "o1-AAAAAAAA.doc-0123456789abcdef",
    "o1-aaaaaaaa.doc-0123456789abcdeg", "x" * 300, "o1-aaaaaaaa.doc-0123456789abcdef\x00",
])
def test_identifiers_are_strictly_checked(tmp_path: Path, identifier: str) -> None:
    """TEST-AUTO-06"""
    store = AutosaveStore(tmp_path / "store")
    for call in (store.get, store.discard):
        with pytest.raises(AutosaveError) as refused:
            call(identifier)
        assert refused.value.code == "unknown_recovery"


def test_the_running_session_cannot_be_recovered_or_discarded_from_itself(tmp_path: Path) -> None:
    """TEST-AUTO-07"""
    store = AutosaveStore(tmp_path / "store")
    store.write(DOC, snapshot_source(tmp_path / "work"), title="A", origin="new")
    own = f"{store.owner}.{DOC}"
    for call in (store.get, store.discard):
        with pytest.raises(AutosaveError):
            call(own)
    assert (store.root / store.owner / DOC / "meta.json").is_file()


def test_discard_removes_the_snapshot_and_an_empty_session_folder(tmp_path: Path) -> None:
    """TEST-AUTO-08"""
    store = AutosaveStore(tmp_path / "store")
    store.write(DOC, snapshot_source(tmp_path / "work"), title="A", origin="new")
    dead(store)
    other = AutosaveStore(tmp_path / "store")
    [item] = other.recoverable()
    other.discard(item.id)
    assert other.recoverable() == [] and not (other.root / store.owner).exists()


def test_a_snapshot_over_the_size_limit_or_a_hard_link_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-AUTO-09"""
    store = AutosaveStore(tmp_path / "store")
    source = snapshot_source(tmp_path / "work")
    monkeypatch.setattr(autosave, "MAX_SNAPSHOT_BYTES", 10)
    with pytest.raises(AutosaveError) as big:
        store.write(DOC, source, title="A", origin="new")
    assert big.value.code == "too_large"
    monkeypatch.undo()
    linked = tmp_path / "work" / "linked.docx"
    os.link(source, linked)
    with pytest.raises(AutosaveError) as special:
        store.write(DOC, linked, title="A", origin="new")
    assert special.value.code == "special_file"
    exe = tmp_path / "work" / "x.exe"
    exe.write_bytes(b"MZ")
    with pytest.raises(AutosaveError) as suffix:
        store.write(DOC, exe, title="A", origin="new")
    assert suffix.value.code == "bad_suffix"


def test_old_many_and_large_snapshots_of_dead_sessions_are_removed_oldest_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-AUTO-10"""
    root = tmp_path / "store"
    names = [f"doc-{index:016x}" for index in range(5)]
    sessions = []
    for name in names:  # five dead sessions, one document each
        session = AutosaveStore(root)
        session.owner = f"o{100 + len(sessions)}-0000000{len(sessions)}"
        session.write(name, snapshot_source(tmp_path / "work", name), title=name, origin="new")
        dead(session)
        sessions.append(session)
    clock = time.time()
    for index, session in enumerate(sessions):  # distinct ages: session 0 is the oldest
        meta = root / session.owner / names[index] / "meta.json"
        os.utime(meta, (clock - (50 - index) * 3600, clock - (50 - index) * 3600))
    keeper = AutosaveStore(root)
    monkeypatch.setattr(autosave, "MAX_SETS", 3)
    keeper.enforce_limits(clock)
    assert len(keeper.recoverable()) == 3
    remaining = {item.title for item in keeper.recoverable()}
    assert names[0] not in remaining and names[1] not in remaining and names[4] in remaining
    monkeypatch.setattr(autosave, "MAX_SETS", 30)
    keeper.enforce_limits(clock + (autosave.MAX_AGE_DAYS + 1) * 86400)
    assert keeper.recoverable() == []
    monkeypatch.setattr(autosave, "MAX_TOTAL_BYTES", 1)  # and by bytes
    again = AutosaveStore(root)
    again.owner = "o900-00000000"
    again.write(names[0], snapshot_source(tmp_path / "work", "z"), title="z", origin="new")
    dead(again)
    AutosaveStore(root).enforce_limits()
    assert AutosaveStore(root).recoverable() == []


def test_snapshots_of_a_running_session_are_never_removed_for_age(tmp_path: Path) -> None:
    """TEST-AUTO-11"""
    store = AutosaveStore(tmp_path / "store")
    store.write(DOC, snapshot_source(tmp_path / "work"), title="A", origin="new")
    store.enforce_limits(time.time() + 400 * 86400)
    assert (store.root / store.owner / DOC / "meta.json").is_file()


def test_a_normal_exit_keeps_only_the_documents_named(tmp_path: Path) -> None:
    """TEST-AUTO-12"""
    store = AutosaveStore(tmp_path / "store")
    other = "doc-fedcba9876543210"
    store.write(DOC, snapshot_source(tmp_path / "work"), title="keep", origin="new")
    store.write(other, snapshot_source(tmp_path / "work", "b", "b.docx"), title="drop", origin="new")
    store.close_session({DOC})
    dead(store)
    assert [item.title for item in AutosaveStore(tmp_path / "store").recoverable()] == ["keep"]
    again = AutosaveStore(tmp_path / "store2")
    again.write(DOC, snapshot_source(tmp_path / "work", "c", "c.docx"), title="x", origin="new")
    again.close_session(set())
    assert not (again.root / again.owner).exists()


# --- the editors ----------------------------------------------------------------------------------------------------

class SnapshotSession(OpenedSession):
    """A fake editor that writes a real document when asked to store a copy, like the real one does."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.working = folder
        self.folder = folder
        self.text = "unsaved edit"
        self.agent.call.side_effect = self.call

    def call(self, name: str, arguments: Any = None, **kwargs: Any) -> Any:
        if name == "state":
            return {"modified": self.modified}
        if name == "store_copy":
            make_docx(self.working, str(arguments["name"]) + ".docx", self.text)
        return {}


def rig(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **options: Any) -> Any:
    editors, made, copies = build(monkeypatch, tmp_path, **options)
    editors._service.editor_profiles = tmp_path / "profiles"
    editors._service.editor_profiles.mkdir()
    count = [0]

    def new() -> SnapshotSession:
        count[0] += 1
        made.append(SnapshotSession(tmp_path / f"editor{count[0]}"))
        (tmp_path / f"editor{count[0]}").mkdir()
        return made[-1]

    monkeypatch.setattr(editors, "_new_session", new)
    monkeypatch.setattr(module.EmbeddedEditors, "autosave_seconds", staticmethod(lambda: 0))
    return editors, made, copies


def start(editors: Any, made: list[SnapshotSession], kind: str = "writer", modified: bool = True) -> str:
    identifier = editors.start(kind, REGION)
    wait_ready(editors, identifier)
    made[-1].modified = modified
    editors._slots[identifier].document = {"modified": modified}
    return identifier


def test_a_snapshot_copies_the_unsaved_document_without_saving_or_marking_it_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-13"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    identifier = start(editors, made)
    slot = editors._slots[identifier]
    assert editors.snapshot(slot) is True
    names = [c.args[0] for c in made[0].agent.call.call_args_list if c.args]
    assert "store_copy" in names and "mark_saved" not in names
    assert slot.destination is None and editors.status()["documents"][0]["modified"] is True
    assert editors.status()["documents"][0]["autosaved_at"].endswith("Z")
    assert not (tmp_path / "editor1" / "autosave.docx").exists()  # the editor's scratch copy is removed


def test_opened_documents_snapshots_never_touch_the_original(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-AUTO-14"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    original = make_docx(tmp_path / "user")
    before = (sha(original), original.stat().st_mtime_ns)
    identifier = editors.open_file(original, REGION)
    wait_ready(editors, identifier)
    made[0].modified = True
    editors._slots[identifier].document = {"modified": True}
    assert editors.snapshot(editors._slots[identifier])
    dead_store = editors._autosave
    assert (sha(original), original.stat().st_mtime_ns) == before
    meta = json.loads((dead_store.root / dead_store.owner / identifier / "meta.json").read_text(encoding="utf-8"))
    assert meta["origin"] == "opened" and meta["source_name"] == "letter.docx"


def test_the_background_loop_snapshots_only_documents_with_unsaved_work_and_only_when_switched_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-15"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    monkeypatch.setattr(module.EmbeddedEditors, "AUTOSAVE_TICK", 0.05)
    dirty = start(editors, made, "writer", True)
    clean = start(editors, made, "sheets", False)
    time.sleep(0.4)  # interval 0 = off
    assert editors._slots[dirty].autosaved_at == ""
    monkeypatch.setattr(module.EmbeddedEditors, "autosave_seconds", staticmethod(lambda: 0.01))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not editors._slots[dirty].autosaved_at:
        time.sleep(0.05)
    assert editors._slots[dirty].autosaved_at and editors._slots[clean].autosaved_at == ""
    names = [c.args[0] for c in made[1].agent.call.call_args_list if c.args]
    assert "store_copy" not in names  # an unchanged document is never copied
    editors.shutdown()


def test_a_save_in_progress_is_not_interrupted_by_a_snapshot(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-AUTO-16"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    identifier = start(editors, made)
    slot = editors._slots[identifier]
    assert slot.saving.acquire(blocking=False)
    try:
        assert editors.snapshot(slot) is False
    finally:
        slot.saving.release()
    assert not [c for c in made[0].agent.call.call_args_list if c.args and c.args[0] == "store_copy"]


def test_a_failing_editor_never_turns_a_snapshot_into_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-AUTO-17"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    identifier = start(editors, made)
    made[0].agent.call.side_effect = module.AgentError("editor_not_answering")
    assert editors.snapshot(editors._slots[identifier]) is False


def test_closing_without_saving_removes_the_snapshot_and_keeping_the_document_keeps_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-18"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    identifier = start(editors, made)
    editors.snapshot(editors._slots[identifier])
    folder = editors._autosave.root / editors._autosave.owner / identifier
    with pytest.raises(module.EditorProblem):
        editors.close(False, identifier)  # unsaved: refused, and the snapshot stays
    assert (folder / "meta.json").is_file()
    editors.close(True, identifier)  # the person chose to discard
    assert not folder.exists()


def test_shutdown_takes_a_last_snapshot_and_a_new_run_offers_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-19"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    start(editors, made, "writer", True)
    start(editors, made, "sheets", False)
    editors.shutdown()
    names = [c.args[0] for c in made[0].agent.call.call_args_list if c.args]
    assert "store_copy" in names  # the unsaved one was copied at the end
    assert "store_copy" not in [c.args[0] for c in made[1].agent.call.call_args_list if c.args]
    dead(editors._autosave)
    later = AutosaveStore(editors._autosave.root)
    assert [item.kind for item in later.recoverable()] == ["writer"]


def test_restoring_opens_an_untitled_unsaved_tab_and_keeps_the_snapshot_until_it_has_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-20"""
    editors, made, copies = rig(monkeypatch, tmp_path)
    old = AutosaveStore(tmp_path / "profiles-autosave")
    old.write(DOC, make_docx(tmp_path / "work", "old.docx", "from the crashed session"), title="Letter", origin="new")
    dead(old)
    [item] = editors.recoverable()
    identifier = editors.restore(item.id, REGION)
    wait_ready(editors, identifier)
    slot = editors._slots[identifier]
    assert slot.destination is None and slot.title == "Recovered Letter" and slot.workcopy
    assert made[0].existing is not None and copies.root in made[0].existing.parents  # a private, validated copy
    tab = editors.status()["documents"][0]
    assert tab["modified"] is True and tab["title"] == "Recovered Letter"
    with pytest.raises(module.EditorProblem):
        editors.close(False, identifier)  # unsaved until it is saved under a name
    assert editors.restore(item.id, REGION) == identifier  # a second request shows the same tab
    assert len(editors.recoverable()) == 1  # the old snapshot is still there ...
    made[0].modified = True
    assert editors.snapshot(slot)
    assert editors.recoverable() == [] or all(i.id != item.id for i in editors.recoverable())  # ... until now


HOSTILE = sorted(n for n, (kind, _) in FIXTURES.items() if kind in ("writer", "sheets", "slides"))


@pytest.mark.parametrize("name", HOSTILE)
def test_restoring_refuses_unsafe_snapshots_and_keeps_them(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-21: a snapshot is checked like any file; a planted hostile one never reaches an editor."""
    editors, made, copies = rig(monkeypatch, tmp_path)
    store = AutosaveStore(tmp_path / "profiles-autosave")
    (tmp_path / "work").mkdir()
    _, build_fixture = FIXTURES[name]
    hostile = build_fixture(tmp_path / "work", "http://192.0.2.1/canary")
    if hostile.suffix.lower() not in autosave.SUFFIXES:
        with pytest.raises(AutosaveError):  # the store only ever holds the three formats the editor writes
            store.write(DOC, hostile, title="Hostile", origin="new")
        return
    store.write(DOC, hostile, title="Hostile", origin="new")
    dead(store)
    [item] = editors.recoverable()
    with pytest.raises((module.DocumentRefused, module.EditorProblem)):
        editors.restore(item.id, REGION)
    assert made == [] and copies.session_ids() == []
    assert len(editors.recoverable()) == 1  # kept: nothing is removed because a check failed


def test_a_snapshot_of_a_file_the_person_opened_needs_opening_to_be_enabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-22"""
    editors, made, _ = rig(monkeypatch, tmp_path, enabled=False)
    store = AutosaveStore(tmp_path / "profiles-autosave")
    store.write(DOC, make_docx(tmp_path / "work", "a.docx"), title="Opened one", origin="opened", source_name="a.docx")
    store.write("doc-1111111111111111", make_docx(tmp_path / "work", "b.docx"), title="Made here", origin="new")
    dead(store)
    items = {item.title: item for item in editors.recoverable()}
    with pytest.raises(module.EditorRefused) as refused:
        editors.restore(items["Opened one"].id, REGION)
    assert refused.value.code == "opening_disabled" and made == []
    identifier = editors.restore(items["Made here"].id, REGION)  # made in the application: allowed
    wait_ready(editors, identifier)


def test_discarding_a_recovery_item_and_unknown_items(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-AUTO-23"""
    editors, _, _ = rig(monkeypatch, tmp_path)
    store = AutosaveStore(tmp_path / "profiles-autosave")
    store.write(DOC, make_docx(tmp_path / "work", "a.docx"), title="x", origin="new")
    dead(store)
    [item] = editors.recoverable()
    editors.discard_recovery(item.id)
    assert editors.recoverable() == []
    with pytest.raises(module.EditorProblem) as unknown:
        editors.discard_recovery(item.id)
    assert unknown.value.status == 404


def test_an_unexpected_error_in_one_round_never_ends_the_autosave_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-AUTO-24"""
    editors, made, _ = rig(monkeypatch, tmp_path)
    monkeypatch.setattr(module.EmbeddedEditors, "AUTOSAVE_TICK", 0.05)
    monkeypatch.setattr(module.EmbeddedEditors, "autosave_seconds", staticmethod(lambda: 0.01))
    real = module.EmbeddedEditors.snapshot
    calls = {"count": 0}

    def flaky(self: Any, slot: Any, timeout: float = 30.0) -> bool:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("unexpected")
        return real(self, slot, timeout)

    monkeypatch.setattr(module.EmbeddedEditors, "snapshot", flaky)
    identifier = start(editors, made)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not editors._slots[identifier].autosaved_at:
        time.sleep(0.05)
    assert calls["count"] >= 2 and editors._slots[identifier].autosaved_at  # the loop survived the error
    editors.shutdown()
