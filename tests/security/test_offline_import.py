"""Licence, update and model-pack import (TEST-OFF). Keys are made for the test and discarded."""

import base64
import datetime
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from core import app_settings, offline, signed
from core.signed import SignedError
from core.updates import verify_manifest

KEY = Ed25519PrivateKey.generate()
PUBLIC = KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
TODAY = datetime.date.today()


@pytest.fixture(autouse=True)
def trusted() -> Iterator[None]:
    before = signed.TRUSTED_KEYS
    signed.TRUSTED_KEYS = {"test": PUBLIC}
    yield
    signed.TRUSTED_KEYS = before


def sealed(path: Path, purpose: str, body: dict[str, Any]) -> Path:
    payload = json.dumps(body).encode()
    path.write_text(json.dumps({
        "format": 1, "key_id": "test", "payload": base64.b64encode(payload).decode(),
        "signature": base64.b64encode(KEY.sign(signed.message(purpose, payload))).decode(),
    }), encoding="utf-8")
    return path


def licence(folder: Path, features: list[str], installation: str | None = None) -> Path:
    return sealed(folder / "a.ioailicense", "license", {
        "product": "innovative-office-ai", "license_id": "T", "customer": "Test", "edition": "test",
        "features": features, "issued": "2020-01-01", "expires": "2999-01-01", "installation_id": installation,
    })


def package(folder: Path, kind: str, sequence: int, version: str = "9.0.0", content: bytes = b"data") -> Path:
    (folder / "files").mkdir(parents=True, exist_ok=True)
    (folder / "files" / "part.bin").write_bytes(content)
    body: dict[str, Any] = {
        "product": "innovative-office-ai", "version": version, "sequence": sequence, "min_version": "0.0.0",
        "files": [{"name": "part.bin", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}],
    }
    if kind == "model-pack":
        body["model"] = {"id": "test-model", "name": "Test", "task": "translation", "languages": ["en", "hi"],
                         "ram_mb": 10, "license": "test only"}
    return sealed(folder / "p.ioaimanifest", kind, body)


def refused(call: Any) -> str:
    with pytest.raises(SignedError) as caught:
        call()
    return caught.value.code


def test_licence_is_kept_bound_to_this_installation_and_rechecked(tmp_path: Path) -> None:
    """TEST-OFF-01"""
    data = tmp_path / "data"
    assert offline.current_license(data) == (None, "none")
    own = offline.installation_id(data)
    assert offline.installation_id(data) == own
    assert refused(lambda: offline.import_license(data, licence(tmp_path, [], "0" * 32))) == "wrong_installation"
    offline.import_license(data, licence(tmp_path, ["translation"], own))
    assert offline.entitled(data, "translation") and not offline.entitled(data, "ai")
    stored = data / "offline" / "license.ioailicense"
    stored.write_bytes(stored.read_bytes().replace(b'"signature": "', b'"signature": "AAAA'))
    assert offline.current_license(data)[0] is None and not offline.entitled(data, "translation")
    offline.import_license(data, licence(tmp_path, [], own))
    assert offline.current_license(data, TODAY - datetime.timedelta(days=30)) == (None, "clock_turned_back")


def test_an_expired_licence_is_renewed_from_local_media(tmp_path: Path) -> None:
    """TEST-OFF-05: the new file replaces the expired one; a changed one does not."""
    data, media = tmp_path / "data", tmp_path / "usb"
    media.mkdir()
    offline.import_license(data, licence(tmp_path, ["translation"]))
    later = datetime.date(2999, 2, 1)
    assert offline.current_license(data, later) == (None, "expired")
    renewed = sealed(media / "new.ioailicense", "license", {
        "product": "innovative-office-ai", "license_id": "T2", "customer": "Test", "edition": "test",
        "features": ["translation"], "issued": "2020-01-01", "expires": "3999-01-01", "installation_id": None,
    })
    good = renewed.read_bytes()
    renewed.write_bytes(good.replace(b'"signature": "', b'"signature": "AAAA'))
    with pytest.raises(SignedError):
        offline.import_license(data, renewed)
    assert offline.current_license(data, later) == (None, "expired")
    renewed.write_bytes(good)
    offline.import_license(data, renewed)
    kept, state = offline.current_license(data, later)
    assert kept is not None and kept.license_id == "T2" and state == ""


def test_no_key_file_means_nothing_is_trusted(tmp_path: Path) -> None:
    """TEST-OFF-02: keys come from the application folder only, and a damaged file configures none."""
    path = licence(tmp_path, [])
    assert offline.load_trusted_keys(None) == 0
    assert refused(lambda: offline.import_license(tmp_path / "data", path)) == "unknown_key"
    (tmp_path / offline.KEY_FILE).write_text(json.dumps({"test": base64.b64encode(PUBLIC).decode()}), encoding="utf-8")
    assert offline.load_trusted_keys(tmp_path) == 1
    offline.import_license(tmp_path / "data", path)
    for damaged in ("[]", "{", '{"test":"AAAA"}', '{"test":5}'):
        (tmp_path / offline.KEY_FILE).write_text(damaged, encoding="utf-8")
        assert offline.load_trusted_keys(tmp_path) == 0, damaged


def test_update_is_staged_once_and_never_rolled_back(tmp_path: Path) -> None:
    """TEST-OFF-03"""
    data = tmp_path / "data"
    first = package(tmp_path / "u1", "update", 5)
    offline.import_update(data, first, "0.1.0")
    assert (offline.staged_update(data) or {})["version"] == "9.0.0"
    assert refused(lambda: offline.import_update(data, first, "0.1.0")) == "not_newer"
    older = package(tmp_path / "u0", "update", 4, "10.0.0")
    assert refused(lambda: offline.import_update(data, older, "0.1.0")) == "not_newer"
    changed = package(tmp_path / "u2", "update", 6)
    (tmp_path / "u2" / "files" / "part.bin").write_bytes(b"datA")
    assert refused(lambda: offline.import_update(data, changed, "0.1.0")) == "files_differ"
    (tmp_path / "u2" / "files" / "part.bin").write_bytes(b"data")
    (tmp_path / "u2" / "files" / "extra.dll").write_bytes(b"x")
    assert refused(lambda: offline.import_update(data, changed, "0.1.0")) == "files_differ"
    assert not list((data / "offline").glob("staging-*")) and (offline.staged_update(data) or {})["version"] == "9.0.0"


def test_model_packs_need_the_licence_feature(tmp_path: Path) -> None:
    """TEST-OFF-04"""
    data = tmp_path / "data"
    manifest = package(tmp_path / "m", "model-pack", 1)
    assert refused(lambda: offline.import_model(data, manifest, "0.1.0")) == "not_licensed"
    offline.import_license(data, licence(tmp_path, ["ai"]))
    assert refused(lambda: offline.import_model(data, manifest, "0.1.0")) == "not_licensed"
    offline.import_license(data, licence(tmp_path, ["translation"]))
    offline.import_model(data, manifest, "0.1.0")
    assert [m["id"] for m in offline.installed_models(data)] == ["test-model"]
    assert not offline.remove_model(data, "../..") and offline.remove_model(data, "test-model")
    assert offline.installed_models(data) == [] and data.is_dir()
    # An update signature is not a model-pack signature.
    assert refused(lambda: offline.import_model(data, package(tmp_path / "w", "update", 9), "0.1.0")) == "bad_signature"


def test_provisioned_defaults_apply_only_until_the_user_chooses(tmp_path: Path) -> None:
    """TEST-OEM-01"""
    data, application = tmp_path / "data", tmp_path / "app"
    data.mkdir()
    application.mkdir()
    (application / app_settings.PROVISIONING).write_text('{"theme":"light","low_disk_gb":999}', encoding="utf-8")
    assert app_settings.load(data, application) == app_settings.AppSettings(theme="light")
    app_settings.save(data, app_settings.AppSettings(theme="dark"))
    assert app_settings.load(data, application).theme == "dark"


@pytest.mark.parametrize("notes", [1, "x" * 4001, "a\x1b[31m", "a\u202eb"])
def test_notes_are_short_plain_text(tmp_path: Path, notes: object) -> None:
    source = sealed(tmp_path / "u.ioaimanifest", "update", {
        "product": "innovative-office-ai", "version": "9.0.0", "sequence": 1, "min_version": "0.0.0", "notes": notes,
        "files": [{"name": "a.zip", "size": 1, "sha256": "0" * 64}]})
    assert refused(lambda: verify_manifest(source.read_bytes(), kind="update", installed_version="0.1.0",
                                           highest_sequence=0)) == "malformed"


def test_a_kept_update_says_what_it_is(tmp_path: Path) -> None:
    """What Settings show before it is installed: version, size and the vendor's words."""
    assert offline.staged_update(tmp_path / "data") is None
    (tmp_path / "files").mkdir()
    (tmp_path / "files" / "a.zip").write_bytes(b"12345")
    offline.import_update(tmp_path / "data", sealed(tmp_path / "u.ioaimanifest", "update", {
        "product": "innovative-office-ai", "version": "9.0.0", "sequence": 1, "min_version": "0.0.0",
        "notes": "Faster.\nतेज़",
        "files": [{"name": "a.zip", "size": 5, "sha256": hashlib.sha256(b"12345").hexdigest()}]}), "0.1.0")
    assert offline.staged_update(tmp_path / "data") == {"version": "9.0.0", "size": 5, "notes": "Faster.\nतेज़"}
