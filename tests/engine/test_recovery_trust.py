"""TEST-REC-01..11: the recovery trust model (ADR 0013).

A snapshot is offered and restored only if it carries a seal made by this installation for this exact place in the
store; integrity (SHA-256) is checked as well; validation of the content happens afterwards, as for any file. Anything
else is untrusted: not offered, not opened, not deleted for that reason."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_autosave import DOC, dead, rig, snapshot_source
from test_embed_multidoc import REGION

from engine.autosave import AutosaveError, AutosaveStore, Seal, windows_seal
from engine.embed import manager as module

KEY = bytes(range(32))


def store_with(root: Path, key: bytes | None = KEY) -> AutosaveStore:
    return AutosaveStore(root, seal_factory=lambda _root: None if key is None else Seal(key))


def written(tmp_path: Path, *, origin: str = "new", key: bytes | None = KEY) -> AutosaveStore:
    store = store_with(tmp_path / "store", key)
    store.write(DOC, snapshot_source(tmp_path / "work"), title="Letter", origin=origin)
    dead(store)
    return store


def meta_path(store: AutosaveStore) -> Path:
    return store.root / store.owner / DOC / "meta.json"


def edit_meta(store: AutosaveStore, **changes: Any) -> None:
    data = json.loads(meta_path(store).read_text(encoding="utf-8"))
    data.update(changes)
    meta_path(store).write_text(json.dumps(data), encoding="utf-8")


def later(store: AutosaveStore, key: bytes | None = KEY) -> AutosaveStore:
    return store_with(store.root, key)


def test_a_sealed_snapshot_is_offered_and_its_seal_covers_the_place_it_was_written(tmp_path: Path) -> None:
    """TEST-REC-01"""
    store = written(tmp_path)
    meta = json.loads(meta_path(store).read_text(encoding="utf-8"))
    assert meta["version"] == 2 and len(meta["seal"]) == 64
    [item] = later(store).recoverable()
    assert item.sha256 == meta["sha256"]
    assert later(store).untrusted_count() == 0


@pytest.mark.parametrize("field, value", [
    ("origin", "opened"), ("title", "Another title"), ("source_name", "x.docx"), ("saved_at", "2030-01-01T00:00:00Z"),
])
def test_a_changed_description_loses_its_seal(tmp_path: Path, field: str, value: str) -> None:
    """TEST-REC-02: for example a made-here snapshot relabelled "opened" or the other way round."""
    store = written(tmp_path)
    edit_meta(store, **{field: value})
    other = later(store)
    assert other.recoverable() == [] and other.untrusted_count() == 1
    with pytest.raises(AutosaveError) as refused:
        other.get(f"{store.owner}.{DOC}")
    assert refused.value.code == "recovery_untrusted"


def test_a_snapshot_changed_together_with_its_record_is_untrusted_not_just_damaged(tmp_path: Path) -> None:
    """TEST-REC-03: someone who can write the folder can fix the digest and size, but cannot make the seal."""
    store = written(tmp_path)
    folder = store.root / store.owner / DOC
    snapshot = next(folder.glob("snap-*.docx"))
    snapshot.write_bytes(snapshot.read_bytes() + b"planted")
    import hashlib

    edit_meta(store, sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest(), size=snapshot.stat().st_size)
    other = later(store)
    assert other.recoverable() == []
    with pytest.raises(AutosaveError) as refused:
        other.get(f"{store.owner}.{DOC}")
    assert refused.value.code == "recovery_untrusted"


def test_a_snapshot_moved_to_another_place_in_the_store_is_untrusted(tmp_path: Path) -> None:
    """TEST-REC-04: copying a valid folder under another owner or document name does not carry its trust along."""
    store = written(tmp_path)
    folder = store.root / store.owner / DOC
    other_document = store.root / store.owner / "doc-fedcba9876543210"
    other_document.mkdir()
    for part in folder.iterdir():
        (other_document / part.name).write_bytes(part.read_bytes())
    other = later(store)
    assert [item.id for item in other.recoverable()] == [f"{store.owner}.{DOC}"]  # the original is still trusted
    assert other.untrusted_count() == 1  # the copy is not


def test_a_snapshot_sealed_with_another_key_is_untrusted(tmp_path: Path) -> None:
    """TEST-REC-05: another account, another computer or a planted store."""
    store = written(tmp_path)
    other = later(store, key=bytes(reversed(range(32))))
    assert other.recoverable() == [] and other.untrusted_count() == 1


def test_a_snapshot_from_an_older_build_without_a_seal_is_kept_but_not_offered(tmp_path: Path) -> None:
    """TEST-REC-06"""
    store = written(tmp_path)
    data = json.loads(meta_path(store).read_text(encoding="utf-8"))
    data.pop("seal")
    data["version"] = 1
    meta_path(store).write_text(json.dumps(data), encoding="utf-8")
    other = later(store)
    assert other.recoverable() == [] and other.untrusted_count() == 1
    other.enforce_limits()
    assert meta_path(store).exists()  # not deleted merely for being untrusted


def test_a_seal_that_is_missing_or_malformed_is_untrusted(tmp_path: Path) -> None:
    """TEST-REC-07"""
    for tag in ("", "zz", "0" * 64, None, 5):
        store = written(tmp_path / str(tag))
        edit_meta(store, seal=tag)
        assert later(store).recoverable() == []


def test_without_a_key_nothing_is_offered_and_nothing_breaks(tmp_path: Path) -> None:
    """TEST-REC-08: where protection cannot be established the recovery path stays closed."""
    store = written(tmp_path, key=None)
    assert "seal" not in json.loads(meta_path(store).read_text(encoding="utf-8"))
    other = later(store, key=None)
    assert other.recoverable() == []
    with pytest.raises(AutosaveError) as refused:
        other.get(f"{store.owner}.{DOC}")
    assert refused.value.code == "recovery_untrusted"


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows data protection is the Windows key store")
def test_the_key_is_kept_under_windows_data_protection(tmp_path: Path) -> None:
    """TEST-REC-09: the key file is not the key, and it only opens for its own purpose."""
    from core import dpapi

    first = windows_seal(tmp_path / "keys")
    assert first is not None
    stored = (tmp_path / "keys" / "seal.key").read_bytes()
    raw = dpapi.unprotect(stored, b"innovative-office-ai:recovery-seal:v1")
    assert len(raw) == 32 and raw not in stored
    with pytest.raises(OSError):
        dpapi.unprotect(stored)  # the assistant-history purpose cannot open it
    second = windows_seal(tmp_path / "keys")
    assert second is not None
    meta: dict[str, Any] = {
        "version": 2, "file": "snap-1.docx", "sha256": "0" * 64, "size": 1, "title": "t", "origin": "new",
        "source_name": "", "saved_at": "2030-01-01T00:00:00Z",
    }
    meta["seal"] = first.sign("o1-aaaaaaaa", DOC, meta)
    assert second.check("o1-aaaaaaaa", DOC, meta)  # the same key comes back


def previous_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AutosaveStore:
    """Exercise restore checks with matching seals even where Windows DPAPI is absent."""
    root = tmp_path / "profiles-autosave"
    if sys.platform == "win32":
        return AutosaveStore(root)
    # Test-only key for both simulated sessions. Real Mac Keychain coverage is in test_mac_checkpoints.
    monkeypatch.setattr(module, "AutosaveStore", store_with)
    return store_with(root)


def test_a_file_swapped_after_the_check_is_refused_at_restore(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-REC-10: the private copy must be the bytes the seal vouched for."""
    editors, made, copies = rig(monkeypatch, tmp_path)
    old = previous_session(monkeypatch, tmp_path)
    old.write(DOC, snapshot_source(tmp_path / "work"), title="Letter", origin="new")
    dead(old)
    [item] = editors.recoverable()
    real_get = type(editors.store()).get

    def swapped(self: AutosaveStore, item_id: str) -> Any:
        found, path = real_get(self, item_id)
        path.write_bytes(path.read_bytes() + b"\x00")  # changed between the check and the copy
        return found, path

    monkeypatch.setattr(type(editors.store()), "get", swapped)
    with pytest.raises(module.EditorProblem) as refused:
        editors.restore(item.id, REGION)
    assert refused.value.code == "recovery_damaged"
    assert made == [] and copies.session_ids() == []  # nothing reached an editor; the private copy was removed


def test_an_untrusted_snapshot_is_refused_at_restore_and_never_reaches_an_editor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-REC-11"""
    editors, made, copies = rig(monkeypatch, tmp_path)
    old = previous_session(monkeypatch, tmp_path)
    old.write(DOC, snapshot_source(tmp_path / "work"), title="Letter", origin="new")
    dead(old)
    [item] = editors.recoverable()
    edit_meta(old, origin="opened")  # tampered after it was listed
    with pytest.raises(module.EditorProblem) as refused:
        editors.restore(item.id, REGION)
    assert (refused.value.code, refused.value.status) == ("recovery_untrusted", 409)
    assert made == [] and copies.session_ids() == []
