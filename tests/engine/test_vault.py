"""Secure Locker vault (TEST-VLT-*): real AES-GCM and scrypt, real files, the real API. Synthetic content only."""

import hashlib
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_pdf import Client, client  # noqa: F401 - the fixture is used by name

from core import document_views, vault_views
from core.locker import LockerError
from core.vault import ITEMS, Vault

PASSWORD = "correct horse battery"  # noqa: S105 - a synthetic test value
SECRET = "Synthetic salary sheet: उदाहरण 4242 confidential".encode()


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def sample(folder: Path, name: str = "salary.xlsx", data: bytes = SECRET * 3000) -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


def new_vault(tmp_path: Path, clock: Clock | None = None) -> Vault:
    vault = Vault(tmp_path / "vault", clock or Clock())
    vault.create(PASSWORD)
    return vault


def test_stored_files_hold_no_readable_content_or_names(tmp_path: Path) -> None:
    """TEST-VLT-01"""
    vault = new_vault(tmp_path)
    source = sample(tmp_path, "payroll-नाम.docx")
    item = vault.add(source, source.name)
    for path in (tmp_path / "vault").rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            assert b"Synthetic salary" not in raw and "उदाहरण".encode() not in raw
            assert b"payroll" not in raw and "payroll" not in path.name and "salary" not in path.name
    stored = tmp_path / "vault" / ITEMS / f"{item}.ioaiitem"
    assert stored.stat().st_size > source.stat().st_size            # authentication tags, nothing missing
    assert b"Synthetic" not in stored.read_bytes()


def test_wrong_password_and_throttling_and_persistence(tmp_path: Path) -> None:
    """TEST-VLT-02: the password is checked, repeated failures wait, a new process unlocks with the right one."""
    clock = Clock()
    vault = new_vault(tmp_path, clock)
    item = vault.add(sample(tmp_path), "salary.xlsx")
    vault.lock()
    with pytest.raises(LockerError) as locked:
        vault.listing()
    assert locked.value.code == "vault_locked"
    for _ in range(5):
        with pytest.raises(LockerError) as wrong:
            vault.unlock("not the password")
        assert wrong.value.code == "wrong_password"
    with pytest.raises(LockerError) as waiting:
        vault.unlock(PASSWORD)                                     # even the right one waits
    assert waiting.value.code == "too_many_attempts" and 0 < vault.retry_after() <= 31
    clock.now += 31
    again = Vault(tmp_path / "vault", clock)                       # "restart": nothing is kept in memory
    assert not again.unlocked()
    again.unlock(PASSWORD)
    assert [row["name"] for row in again.listing()] == ["salary.xlsx"] and again.listing()[0]["id"] == item


def test_export_matches_the_original_and_tampering_is_refused(tmp_path: Path) -> None:
    """TEST-VLT-03"""
    vault = new_vault(tmp_path)
    source = sample(tmp_path, data=os.urandom(200_000) + b"end")
    item = vault.add(source, "random.zip")
    target = tmp_path / "out.zip"
    vault.export(item, target)
    assert hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(source.read_bytes()).digest()
    vault.verify(item)
    with pytest.raises(FileExistsError):
        vault.export(item, target)                                  # an existing file is never replaced

    stored = tmp_path / "vault" / ITEMS / f"{item}.ioaiitem"
    original = stored.read_bytes()
    damaged = bytearray(original)
    damaged[len(damaged) // 2] ^= 1
    stored.write_bytes(bytes(damaged))
    for action in (lambda: vault.verify(item), lambda: vault.export(item, tmp_path / "bad.zip")):
        with pytest.raises(LockerError) as caught:
            action()
        assert caught.value.code == "integrity_failed"
    assert not (tmp_path / "bad.zip").exists()                      # nothing partial is left behind
    stored.write_bytes(original[: len(original) - 20])               # cut short
    with pytest.raises(LockerError):
        vault.verify(item)
    stored.unlink()
    with pytest.raises(LockerError) as missing:
        vault.verify(item)
    assert missing.value.code == "item_missing"


def test_a_changed_index_or_check_is_refused(tmp_path: Path) -> None:
    """TEST-VLT-04"""
    vault = new_vault(tmp_path)
    vault.add(sample(tmp_path), "a.docx")
    vault.lock()
    index = tmp_path / "vault" / "index.ioaivault"
    original = index.read_bytes()
    index.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(LockerError) as caught:
        Vault(tmp_path / "vault").unlock(PASSWORD)
    assert caught.value.code == "vault_damaged"
    index.write_bytes(original)
    meta = tmp_path / "vault" / "vault.meta"
    good = meta.read_bytes()
    meta.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    with pytest.raises(LockerError) as other:
        Vault(tmp_path / "vault").unlock(PASSWORD)
    assert other.value.code == "wrong_password"
    meta.write_bytes(b"junk")
    with pytest.raises(LockerError) as junk:
        Vault(tmp_path / "vault").unlock(PASSWORD)
    assert junk.value.code == "vault_damaged"


def test_it_locks_itself_when_idle_and_use_keeps_it_open(tmp_path: Path) -> None:
    """TEST-VLT-05"""
    clock = Clock()
    vault = new_vault(tmp_path, clock)
    vault.set_idle_minutes(1)
    clock.now += 50
    vault.listing()                                                 # use restarts the clock
    clock.now += 50
    assert vault.unlocked() and vault.seconds_left() == 10
    assert vault.count() == 0
    clock.now += 11
    assert not vault.unlocked()
    with pytest.raises(LockerError):
        vault.listing()
    with pytest.raises(LockerError):
        vault.set_idle_minutes(7)


def test_remove_create_twice_short_password_and_limits(tmp_path: Path) -> None:
    """TEST-VLT-06"""
    vault = new_vault(tmp_path)
    with pytest.raises(LockerError) as again:
        vault.create(PASSWORD)
    assert again.value.code == "vault_exists"
    with pytest.raises(LockerError) as short:
        Vault(tmp_path / "other").create("short")
    assert short.value.code == "password_too_short"
    item = vault.add(sample(tmp_path), "a.docx")
    vault.remove(item)
    assert vault.listing() == [] and not list((tmp_path / "vault" / ITEMS).iterdir())
    with pytest.raises(LockerError) as unknown:
        vault.remove(item)
    assert unknown.value.code == "unknown_item"
    with pytest.raises(LockerError) as no_vault:
        Vault(tmp_path / "none").unlock(PASSWORD)
    assert no_vault.value.code == "no_vault"


@pytest.fixture
def api(client: Client) -> Iterator[Client]:  # noqa: F811
    vault_views.set_vault(None)
    yield client
    vault_views.set_vault(None)


def test_the_whole_flow_over_http_and_nothing_secret_is_logged(api: Client, caplog: pytest.LogCaptureFixture) -> None:
    """TEST-VLT-07: create, import, list, lock, wrong password, unlock, export, verify, remove."""
    caplog.set_level("DEBUG")
    call = api.call
    status, state = call("GET", "/api/v1/vault/")
    assert status == 200 and not state["exists"] and not state["unlocked"]
    assert call("POST", "/api/v1/vault/create/", {"password": "short"})[0] == 422
    status, state = call("POST", "/api/v1/vault/create/", {"password": PASSWORD})
    assert status == 201 and state["unlocked"] and state["count"] == 0
    assert call("POST", "/api/v1/vault/create/", {"password": PASSWORD})[0] == 409

    source = sample(api.folder, "वेतन.xlsx")
    document_views.set_any_picker(lambda: str(source))
    status, reply = call("POST", "/api/v1/vault/import/", {})
    assert status == 201 and reply == {
        "imported": True, "name": "वेतन.xlsx", "added": ["वेतन.xlsx"], "refused": []}
    status, listed = call("GET", "/api/v1/vault/items/")
    item = listed["items"][0]
    assert status == 200 and item["name"] == "वेतन.xlsx" and item["size"] == source.stat().st_size
    assert str(api.folder) not in json.dumps(listed)

    assert call("POST", "/api/v1/vault/lock/", {})[1]["unlocked"] is False
    assert call("GET", "/api/v1/vault/items/")[0] == 409
    assert call("POST", "/api/v1/vault/export/", {"id": item["id"]})[0] == 409
    status, refused = call("POST", "/api/v1/vault/unlock/", {"password": "wrong password 1"})
    assert (status, refused["reason"]) == (401, "wrong_password")
    status, state = call("POST", "/api/v1/vault/unlock/", {"password": PASSWORD})
    assert status == 200 and state["unlocked"] and state["count"] == 1

    target = api.folder / "back.xlsx"
    document_views.set_save_picker(lambda suffix: str(target))
    status, reply = call("POST", "/api/v1/vault/export/", {"id": item["id"]})
    assert (status, reply) == (200, {"saved": True, "name": "back.xlsx"}) and target.read_bytes() == source.read_bytes()
    assert call("POST", "/api/v1/vault/export/", {"id": item["id"]})[0] == 409     # never replaces a file
    assert call("POST", "/api/v1/vault/verify/", {"id": item["id"]})[1] == {"verified": True}

    for body in ({"id": item["id"]}, {"id": item["id"], "confirm": False}, {"id": "../x", "confirm": True}):
        assert call("POST", "/api/v1/vault/remove/", body)[0] == 400, body
    assert call("POST", "/api/v1/vault/remove/", {"id": item["id"], "confirm": True})[0] == 200
    assert call("GET", "/api/v1/vault/items/")[1] == {"items": []}
    assert call("POST", "/api/v1/vault/settings/", {"idle_minutes": 15})[1]["idle_minutes"] == 15
    assert call("POST", "/api/v1/vault/settings/", {"idle_minutes": 7})[0] == 400
    assert call("POST", "/api/v1/vault/unlock/", {"password": PASSWORD, "path": "C:/x"})[0] == 400

    logged = " ".join(record.getMessage() for record in caplog.records)
    assert PASSWORD not in logged and "wrong password 1" not in logged and "वेतन" not in logged


def test_several_files_are_added_and_a_bad_one_does_not_stop_the_rest(api: Client) -> None:
    """TEST-VLT-08"""
    call = api.call
    assert call("POST", "/api/v1/vault/create/", {"password": PASSWORD})[0] == 201
    good = [sample(api.folder, name) for name in ("one.docx", "two.xlsx", "three.txt")]
    chosen = [str(good[0]), str(sample(api.folder, "tool.exe")), str(api.folder / "gone.docx"), *map(str, good[1:])]
    picked = [chosen]
    document_views.set_many_picker(lambda: picked[0])
    try:
        status, reply = call("POST", "/api/v1/vault/import/", {})
        assert status == 201 and reply["added"] == ["one.docx", "two.xlsx", "three.txt"]
        assert [item["name"] for item in reply["refused"]] == ["tool.exe", "gone.docx"]
        assert str(api.folder) not in json.dumps(reply)
        listed = call("GET", "/api/v1/vault/items/")[1]["items"]
        assert [item["name"] for item in listed] == ["one.docx", "three.txt", "two.xlsx"]
        for item in listed:
            assert call("POST", "/api/v1/vault/verify/", {"id": item["id"]})[0] == 200
        assert all(path.read_bytes() == SECRET * 3000 for path in good)
        picked[0] = []
        assert call("POST", "/api/v1/vault/import/", {})[1]["imported"] is False
        picked[0] = [str(good[0])] * 101
        assert call("POST", "/api/v1/vault/import/", {})[1]["reason"] == "too_many_files"
        assert len(call("GET", "/api/v1/vault/items/")[1]["items"]) == 3
    finally:
        document_views.set_many_picker(None)


@pytest.mark.skipif(os.name == "nt", reason="NOT RUN: POSIX modes")
def test_temporary_files_are_private_and_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-VLT-09: only the user can read a temporary file; encrypting never writes readable content to one; and
    nothing is left after success or failure."""
    from contextlib import contextmanager

    from core import atomic, locker, vault

    seen: list[tuple[Path, int, bytes]] = []

    @contextmanager
    def watched(target: Path, *, overwrite: bool = False) -> Iterator[Path]:
        with atomic.atomic_output(target, overwrite=overwrite) as temporary:
            mode = temporary.stat().st_mode & 0o777
            yield temporary
            seen.append((target, mode, temporary.read_bytes()))

    monkeypatch.setattr(vault, "atomic_output", watched)
    monkeypatch.setattr(locker, "atomic_output", watched)
    old = os.umask(0o022)                                          # the usual setting, not the product's stricter one
    try:
        store = new_vault(tmp_path)
        source = sample(tmp_path)
        item = store.add(source, source.name)
        locker.lock(source, tmp_path / "copy.ioailock", PASSWORD)
        assert seen and all(mode == 0o600 and b"Synthetic" not in raw for _, mode, raw in seen)
        assert (tmp_path / "vault").stat().st_mode & 0o777 == 0o700
        assert (tmp_path / "vault" / ITEMS).stat().st_mode & 0o777 == 0o700
        store.export(item, tmp_path / "out.xlsx")
        assert seen[-1][1] == 0o600 and (tmp_path / "out.xlsx").stat().st_mode & 0o777 == 0o600
        stored = tmp_path / "vault" / ITEMS / f"{item}.ioaiitem"
        kept = stored.read_bytes()
        stored.write_bytes(kept[:-1] + bytes([kept[-1] ^ 1]))
        with pytest.raises(LockerError):
            store.export(item, tmp_path / "bad.xlsx")
        with pytest.raises(LockerError):
            locker.unlock(tmp_path / "copy.ioailock", tmp_path / "bad.xlsx", "not the password")
        assert not (tmp_path / "bad.xlsx").exists() and not list(tmp_path.rglob("*.partial"))
    finally:
        os.umask(old)


def test_a_device_key_opens_the_vault_only_after_the_user_turned_it_on(tmp_path: Path) -> None:
    """TEST-VLT-10"""
    key, clock = os.urandom(32), Clock()
    vault = new_vault(tmp_path, clock)
    vault.add(sample(tmp_path), "a.docx")
    with pytest.raises(LockerError) as off:
        vault.unlock_with(key)
    assert off.value.code == "keychain_off"
    vault.lock()
    with pytest.raises(LockerError) as locked:
        vault.remember(key)
    assert locked.value.code == "vault_locked"
    vault.unlock(PASSWORD)
    vault.remember(key)
    assert key not in (tmp_path / "vault" / "device.ioaivault").read_bytes()
    clock.now += 3600                                              # locking by itself still works
    assert not vault.unlocked()
    again = Vault(tmp_path / "vault", clock)
    for wrong in (os.urandom(32), bytes(32)):
        with pytest.raises(LockerError) as refused:
            again.unlock_with(wrong)
        assert refused.value.code == "keychain_refused" and not again.unlocked()
    again.unlock_with(key)
    assert [row["name"] for row in again.listing()] == ["a.docx"]
    device = tmp_path / "vault" / "device.ioaivault"
    kept = device.read_bytes()
    device.write_bytes(kept[:-1] + bytes([kept[-1] ^ 1]))
    again.lock()
    with pytest.raises(LockerError):
        again.unlock_with(key)
    again.stop_remembering()
    assert not again.remembered() and not device.exists()
    again.unlock(PASSWORD)


@pytest.mark.skipif(sys.platform == "win32" or os.getenv("IOAI_TEST_KEYCHAIN") != "1",
                    reason="NOT RUN: writes a disposable item to the real key store; set IOAI_TEST_KEYCHAIN=1")
def test_the_real_keychain_over_http(api: Client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-VLT-11. The Keychain on a Mac, the login keyring (Secret Service) on Linux."""
    if sys.platform == "darwin":
        from engine.mac_checkpoints import forget_keychain_key as forget
        from engine.mac_checkpoints import keychain_key as stored
    else:
        from core.secret_service import forget
        from core.secret_service import key as stored

    service = "com.innovativeofficeai.test." + os.urandom(16).hex()
    monkeypatch.setattr(vault_views, "KEYCHAIN_SERVICE", service)
    call, base = api.call, "/api/v1/vault/"
    try:
        assert call("POST", base + "create/", {"password": PASSWORD})[1]["keychain"] == "off"
        assert call("POST", base + "keychain/unlock/", {})[0] == 409
        assert call("POST", base + "keychain/", {"enabled": True})[1]["keychain"] == "on"
        kept = stored(service, False)
        assert len(kept) == 32 and stored(service, True) == kept    # one key, not a new one each time
        assert not [file for file in tmp_path.rglob("*") if file.is_file() and kept in file.read_bytes()]
        call("POST", base + "lock/", {})
        assert call("GET", base + "items/")[0] == 409
        vault_views.set_vault(None)                                # as after a restart
        assert call("POST", base + "keychain/unlock/", {})[1]["unlocked"] is True
        call("POST", base + "lock/", {})
        assert call("POST", base + "keychain/", {"enabled": True})[0] == 409     # needs the open vault
        assert call("POST", base + "keychain/", {"enabled": False})[1]["keychain"] == "off"
        assert call("POST", base + "keychain/unlock/", {})[0] == 409
        with pytest.raises(ValueError, match="key unavailable"):
            stored(service, False)                           # the item is gone from the Keychain
        assert call("POST", base + "unlock/", {"password": PASSWORD})[0] == 200
    finally:
        forget(service)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="NOT RUN: Linux only")
def test_a_desktop_without_a_keyring_keeps_the_password(api: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-VLT-12"""
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
    call, base = api.call, "/api/v1/vault/"
    assert call("POST", base + "create/", {"password": PASSWORD})[1]["keychain"] == "unavailable"
    status, said = call("POST", base + "keychain/", {"enabled": True})
    assert status >= 400 and "keychain_unavailable" in str(said)
    call("POST", base + "lock/", {})
    assert call("POST", base + "unlock/", {"password": PASSWORD})[0] == 200


def test_the_login_keyring_is_used_on_linux(api: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-VLT-13. The choice of the key store and what happens when it declines, with a stand-in for the keyring."""
    held: dict[str, bytes] = {}

    def key(service: str, create: bool) -> bytes:
        if create:
            held.setdefault(service, os.urandom(32))
        if service not in held:
            raise ValueError("key unavailable")
        return held[service]

    def forget(service: str) -> None:
        held.clear()
        raise ValueError("key unavailable")                         # closed again in the meantime

    monkeypatch.setattr(vault_views, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(vault_views, "secret_service", SimpleNamespace(available=lambda: True, key=key, forget=forget))
    call, base = api.call, "/api/v1/vault/"
    assert call("POST", base + "create/", {"password": PASSWORD})[1]["keychain"] == "off"
    assert call("POST", base + "keychain/", {"enabled": True})[1]["keychain"] == "on"
    call("POST", base + "lock/", {})
    kept = held.copy()
    held.clear()
    assert call("POST", base + "keychain/unlock/", {})[0] >= 400
    held.update(kept)
    assert call("POST", base + "keychain/unlock/", {})[1]["unlocked"] is True
    assert call("POST", base + "keychain/", {"enabled": False})[1]["keychain"] == "off"
