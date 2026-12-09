"""The signed model manifest (TEST-MAN). Throwaway test keys only; no production key exists in the repository."""

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from core import signed
from engine import model_manifest
from engine.assistant_models import LITE, STANDARD


def _keys(private: Ed25519PrivateKey) -> dict[str, bytes]:
    return {"test": private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)}


def _write(folder: Path, private: Ed25519PrivateKey, payload: dict[str, object], key_id: str = "test") -> None:
    raw = json.dumps(payload).encode()
    envelope = {
        "format": 1, "key_id": key_id, "payload": base64.b64encode(raw).decode(),
        "signature": base64.b64encode(private.sign(signed.message(model_manifest.PURPOSE, raw))).decode(),
    }
    (folder / model_manifest.FILE_NAME).write_text(json.dumps(envelope), encoding="utf-8")


def _good() -> dict[str, object]:
    return {"model_id": LITE.id, "licence": LITE.licence, "files": LITE.files}


def test_a_manifest_signed_by_a_trusted_key_for_exactly_these_files_is_verified(tmp_path: Path) -> None:
    """TEST-MAN-01"""
    private = Ed25519PrivateKey.generate()
    _write(tmp_path, private, _good())
    assert model_manifest.status(tmp_path, LITE, _keys(private)) == "verified"


def test_without_a_trusted_key_nothing_is_ever_verified(tmp_path: Path) -> None:
    """TEST-MAN-02: the product has no production key yet, so a real manifest is reported as untrusted, not verified."""
    _write(tmp_path, Ed25519PrivateKey.generate(), _good())
    assert signed.TRUSTED_KEYS == {}
    assert model_manifest.status(tmp_path, LITE) == "untrusted"
    other = Ed25519PrivateKey.generate()
    assert model_manifest.status(tmp_path, LITE, _keys(other)) == "invalid"  # same key id, different key: bad signature


def test_a_changed_pin_another_model_or_a_wrong_purpose_is_invalid(tmp_path: Path) -> None:
    """TEST-MAN-03"""
    private = Ed25519PrivateKey.generate()
    changed = dict(LITE.files)
    changed[LITE.file] = "0" * 64
    _write(tmp_path, private, {**_good(), "files": changed})
    assert model_manifest.status(tmp_path, LITE, _keys(private)) == "invalid"
    _write(tmp_path, private, _good())
    assert model_manifest.status(tmp_path, STANDARD, _keys(private)) == "invalid"  # Lite manifest, Standard slot
    raw = json.dumps(_good()).encode()
    wrong_purpose = {
        "format": 1, "key_id": "test", "payload": base64.b64encode(raw).decode(),
        "signature": base64.b64encode(private.sign(signed.message("licence", raw))).decode(),
    }
    (tmp_path / model_manifest.FILE_NAME).write_text(json.dumps(wrong_purpose), encoding="utf-8")
    assert model_manifest.status(tmp_path, LITE, _keys(private)) == "invalid"


@pytest.mark.parametrize("content", ["", "{", "[]", '{"format": 1}', "x" * (signed.MAX_BYTES + 10)])
def test_damaged_or_oversized_manifests_are_invalid_and_a_missing_one_is_unsigned(tmp_path: Path, content: str) -> None:
    """TEST-MAN-04"""
    assert model_manifest.status(tmp_path, LITE) == "unsigned"
    (tmp_path / model_manifest.FILE_NAME).write_text(content, encoding="utf-8")
    assert model_manifest.status(tmp_path, LITE, {"test": b"\0" * 32}) == "invalid"
