"""Offline verification of documents signed by the company: licences and update manifests (Ed25519).

Only verification lives in the application. Signing keys are kept offline by the company and never ship. No trusted
public key is compiled in yet, so every real document is refused until the owner supplies the production public key.

Envelope: {"format": 1, "key_id": "...", "payload": base64, "signature": base64}. The signature covers the purpose as
well as the payload, so a signed licence cannot be presented as an update manifest.
"""

import base64
import json
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# key_id: 32-byte raw public key. Empty on purpose (see the module note).
TRUSTED_KEYS: Mapping[str, bytes] = {}
MAX_BYTES = 256 * 1024


class SignedError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def message(purpose: str, payload: bytes) -> bytes:
    return f"innovative-office-ai:{purpose}:v1\n".encode() + payload


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _object(data: bytes) -> dict[str, Any]:
    value = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def verify(data: bytes, purpose: str, keys: Mapping[str, bytes] | None = None) -> dict[str, Any]:
    """The signed object, or SignedError. Nothing in the payload is looked at before the signature is verified."""
    trusted = TRUSTED_KEYS if keys is None else keys
    if len(data) > MAX_BYTES:
        raise SignedError("malformed")
    try:
        envelope = _object(data)
        if set(envelope) != {"format", "key_id", "payload", "signature"} or envelope["format"] != 1:
            raise ValueError("envelope")
        key_id = str(envelope["key_id"])
        payload = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
    except (ValueError, TypeError, RecursionError) as error:
        raise SignedError("malformed") from error
    if key_id not in trusted:
        raise SignedError("unknown_key")
    try:
        Ed25519PublicKey.from_public_bytes(trusted[key_id]).verify(signature, message(purpose, payload))
    except (InvalidSignature, ValueError) as error:
        raise SignedError("bad_signature") from error
    try:
        return _object(payload)
    except (ValueError, RecursionError) as error:
        raise SignedError("malformed") from error
