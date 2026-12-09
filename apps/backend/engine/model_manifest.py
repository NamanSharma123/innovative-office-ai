"""The signed manifest of an optional model pack (Lite, Standard).

A pack carries `MODEL-MANIFEST.json`, an Ed25519 envelope (core.signed, purpose "model-pack") over: the model id, the
licence and the SHA-256 of every file in the folder. It adds one thing to the pins compiled into the application: the
company, not just whoever made the folder, vouches for exactly this set of files, which later lets a newer model be
shipped without a new application.

Integrity does not depend on it: `assistant.installed` checks every file against the compiled-in pins first, and a pack
that fails is never run. No trusted production key is compiled in yet (core.signed.TRUSTED_KEYS is empty), so every real
manifest reports "untrusted" until the owner supplies the key. This module never reports "verified" without a signature
that was checked against a trusted key.
"""

from collections.abc import Mapping
from pathlib import Path

from core import signed
from engine.assistant_models import ModelSpec

PURPOSE = "model-pack"
FILE_NAME = "MODEL-MANIFEST.json"


def status(folder: Path, spec: ModelSpec, keys: Mapping[str, bytes] | None = None) -> str:
    """"verified", "unsigned" (no manifest), "untrusted" (signed by a key this application does not trust) or
    "invalid" (damaged, or it does not describe exactly this model's pinned files)."""
    try:
        with (folder / FILE_NAME).open("rb") as handle:
            data = handle.read(signed.MAX_BYTES + 1)
    except OSError:
        return "unsigned"
    try:
        payload = signed.verify(data, PURPOSE, keys)
    except signed.SignedError as error:
        return "untrusted" if error.code == "unknown_key" else "invalid"
    if payload.get("model_id") != spec.id or payload.get("files") != spec.files:
        return "invalid"
    return "verified"
