"""Signed licences and manifests, and file encryption (TEST-SIG, TEST-LOCK). Keys here are made for the test and
discarded; no signing key exists anywhere in the project."""

import base64
import datetime
import hashlib
import http.client
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from core import document_views, locker, signed
from core.licensing import verify_license
from core.signed import SignedError
from core.updates import verify_files, verify_manifest
from ioai_launcher.server import LocalServer

KEY = Ed25519PrivateKey.generate()
KEYS = {"test": KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)}
TODAY = datetime.date(2026, 12, 5)


def envelope(purpose: str, body: Any, key: Ed25519PrivateKey = KEY, key_id: str = "test") -> bytes:
    payload = json.dumps(body).encode()
    return json.dumps({
        "format": 1, "key_id": key_id, "payload": base64.b64encode(payload).decode(),
        "signature": base64.b64encode(key.sign(signed.message(purpose, payload))).decode(),
    }).encode()


LICENSE = {
    "product": "innovative-office-ai", "license_id": "T-1", "customer": "परीक्षण कार्यालय", "edition": "test",
    "features": ["locker"], "issued": "2026-12-01", "expires": "2027-12-01", "installation_id": None,
}


def code(call: Any) -> str:
    with pytest.raises(SignedError) as caught:
        call()
    return caught.value.code


def license_code(body: dict[str, Any], today: datetime.date = TODAY, **extra: Any) -> str:
    return code(lambda: verify_license(
        envelope("license", body), today=today, installation_id="this-pc", keys=KEYS, **extra
    ))


def test_a_valid_licence_gives_its_entitlements() -> None:
    """TEST-SIG-01"""
    result = verify_license(envelope("license", LICENSE), today=TODAY, installation_id="this-pc", keys=KEYS)
    assert result.allows("locker") and not result.allows("ai") and result.customer == "परीक्षण कार्यालय"


def test_the_product_trusts_no_key_yet() -> None:
    """TEST-SIG-02"""
    assert dict(signed.TRUSTED_KEYS) == {}
    assert code(lambda: verify_license(envelope("license", LICENSE), today=TODAY, installation_id="x")) == "unknown_key"


def test_forged_and_altered_documents_are_refused() -> None:
    """TEST-SIG-03"""
    good = envelope("license", LICENSE)
    other = Ed25519PrivateKey.generate()
    altered = json.loads(good)
    altered["payload"] = base64.b64encode(json.dumps({**LICENSE, "features": ["all"]}).encode()).decode()
    for data, expected in (
        (envelope("license", LICENSE, key=other), "bad_signature"),
        (json.dumps(altered).encode(), "bad_signature"),
        # A manifest signature cannot be used as a licence.
        (envelope("update", LICENSE), "bad_signature"),
        (envelope("license", LICENSE, key_id="else"), "unknown_key"),
        (good.replace(b'"format": 1', b'"format": 2'), "malformed"),
        (b'{"format":1,"format":1}', "malformed"),
        (b"x" * (signed.MAX_BYTES + 1), "malformed"),
        (b"[" * 100_000, "malformed"),
    ):
        assert code(lambda data=data: signed.verify(data, "license", KEYS)) == expected


def test_licence_conditions() -> None:
    """TEST-SIG-04"""
    assert license_code(LICENSE, today=datetime.date(2028, 1, 1)) == "expired"
    assert license_code(LICENSE, today=datetime.date(2026, 1, 1)) == "clock_turned_back"
    assert license_code(LICENSE, latest_seen=datetime.date(2027, 1, 1)) == "clock_turned_back"
    assert license_code({**LICENSE, "installation_id": "another-pc"}) == "wrong_installation"
    assert license_code({**LICENSE, "product": "other"}) == "wrong_product"
    assert license_code({**LICENSE, "extra": 1}) == "malformed"


def manifest(files: dict[str, bytes], **changes: Any) -> bytes:
    body = {
        "product": "innovative-office-ai", "version": "0.2.0", "sequence": 5, "min_version": "0.1.0",
        "files": [{"name": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()],
    }
    return envelope("update", {**body, **changes})


def check(data: bytes, installed: str = "0.1.0", sequence: int = 4) -> Any:
    return verify_manifest(data, kind="update", installed_version=installed, highest_sequence=sequence, keys=KEYS)


def test_update_manifest_rollback_and_names(tmp_path: Path) -> None:
    """TEST-SIG-05"""
    files = {"app/program.bin": b"new", "notes.txt": b"n"}
    accepted = check(manifest(files))
    assert accepted.version == (0, 2, 0) and accepted.sequence == 5
    assert code(lambda: check(manifest(files), installed="0.2.0")) == "not_newer"
    assert code(lambda: check(manifest(files), sequence=5)) == "not_newer"
    assert code(lambda: check(manifest(files, min_version="0.1.5"))) == "installed_version_too_old"
    for name in ("../x", "a/../x", "/x", "C:/x", "a\\x", "a:stream", "x.", "x ", ""):
        assert code(lambda name=name: check(manifest({name: b"1"}))) == "malformed", name
    assert code(lambda: check(manifest({"a": b"1", "A": b"2"}))) == "malformed"


def test_update_files_must_be_exactly_those_listed(tmp_path: Path) -> None:
    """TEST-SIG-06"""
    accepted = check(manifest({"app/program.bin": b"new"}))
    (tmp_path / "app").mkdir()
    program = tmp_path / "app" / "program.bin"
    program.write_bytes(b"new")
    verify_files(accepted, tmp_path)
    program.write_bytes(b"neu")
    assert code(lambda: verify_files(accepted, tmp_path)) == "files_differ"
    program.write_bytes(b"new")
    (tmp_path / "added.dll").write_bytes(b"x")
    assert code(lambda: verify_files(accepted, tmp_path)) == "files_differ"


@pytest.mark.parametrize("size", [0, 1, locker.CHUNK, 3 * locker.CHUNK + 5])
def test_locking_and_unlocking_returns_the_same_bytes(tmp_path: Path, size: int) -> None:
    """TEST-LOCK-01"""
    content = (b"abc\x00" * (size // 4 + 1))[:size]
    source = tmp_path / "रिपोर्ट.docx"
    source.write_bytes(content)
    locked, opened = tmp_path / "locked.ioailock", tmp_path / "opened.docx"
    locker.lock(source, locked, "correct horse battery")
    assert source.read_bytes() == content and locker.original_suffix(locked) == ".docx"
    if size > 16:
        assert content[:16] not in locked.read_bytes()
    locker.unlock(locked, opened, "correct horse battery")
    assert opened.read_bytes() == content


def test_wrong_password_and_any_change_publish_nothing(tmp_path: Path) -> None:
    """TEST-LOCK-02"""
    source = tmp_path / "a.txt"
    source.write_bytes(b"secret " * 30_000)
    locked = tmp_path / "a.ioailock"
    locker.lock(source, locked, "correct horse battery")
    good = locked.read_bytes()
    changed = {
        "wrong password": good,
        "one bit": good[:-1] + bytes([good[-1] ^ 1]),
        "last chunk cut off": good[: len(locker.MAGIC) + 28 + locker.CHUNK + locker.TAG],
        "header changed": good.replace(b".txt", b".exe", 1),
        "appended": good + b"x",
    }
    for name, data in changed.items():
        locked.write_bytes(data)
        password = "wrong horse battery" if name == "wrong password" else "correct horse battery"
        with pytest.raises(locker.LockerError) as caught:
            locker.unlock(locked, tmp_path / "out.txt", password)
        assert caught.value.code == "wrong_password_or_damaged", name
        assert sorted(p.name for p in tmp_path.iterdir()) == ["a.ioailock", "a.txt"], name


def test_existing_files_are_kept_and_short_passwords_refused(tmp_path: Path) -> None:
    """TEST-LOCK-03"""
    source = tmp_path / "a.txt"
    source.write_bytes(b"x")
    existing = tmp_path / "a.ioailock"
    existing.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        locker.lock(source, existing, "correct horse battery")
    assert existing.read_bytes() == b"keep"
    with pytest.raises(locker.LockerError):
        locker.lock(source, tmp_path / "b.ioailock", "short")


@pytest.fixture
def api(tmp_path: Path) -> Iterator[Any]:
    server = LocalServer(tmp_path / "data")
    session = server.start()

    def call(path: str, body: Any) -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=60)
        connection.request("POST", path, json.dumps(body), {
            "Authorization": f"Bearer {session.token}", "Origin": session.origin, "Content-Type": "application/json",
        })
        response = connection.getresponse()
        reply = json.loads(response.read())
        connection.close()
        return response.status, reply

    try:
        yield call
    finally:
        document_views.set_any_picker(None)
        document_views.set_save_picker(None)
        assert server.stop()


def test_the_locker_over_http(tmp_path: Path, api: Any, caplog: pytest.LogCaptureFixture) -> None:
    """TEST-LOCK-04"""
    folder = tmp_path / "files"
    folder.mkdir()
    source = folder / "letter.txt"
    source.write_bytes(b"a private letter")
    password = "correct horse battery"  # noqa: S105 - a made-up password for the test

    def pick(path: Path, kind: str) -> str:
        document_views.set_any_picker(lambda: str(path))
        status, reply = api("/api/v1/locker/pick/", {"kind": kind})
        assert status == 200 and str(folder) not in json.dumps(reply), reply
        return str(reply["document"]["id"])

    document = pick(source, "plain")
    locked = folder / "letter.ioailock"
    document_views.set_save_picker(lambda suffix: str(locked))
    body = {"operation": "lock", "document": document, "password": password}
    assert api("/api/v1/locker/run/", body) == (200, {"saved": True, "name": "letter.ioailock"})
    assert api("/api/v1/locker/run/", body)[0] == 409
    status, reply = api("/api/v1/locker/run/", {**body, "password": "short"})
    assert (status, reply["reason"]) == (422, "password_too_short")
    assert api("/api/v1/locker/run/", {**body, "operation": "unlock"})[1]["reason"] == "not_a_locked_file"

    document = pick(locked, "locked")
    opened = folder / "opened.txt"
    document_views.set_save_picker(lambda suffix: str(opened))
    body = {"operation": "unlock", "document": document, "password": "wrong horse battery"}
    assert api("/api/v1/locker/run/", body)[1]["reason"] == "wrong_password_or_damaged" and not opened.exists()
    assert api("/api/v1/locker/run/", {**body, "password": password})[0] == 200
    assert opened.read_bytes() == b"a private letter"
    assert password not in caplog.text
    document_views.set_any_picker(lambda: str(folder / "x.exe"))
    assert api("/api/v1/locker/pick/", {"kind": "plain"})[0] == 400
