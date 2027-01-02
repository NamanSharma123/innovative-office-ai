"""Verification of signed offline update packages and model packs. Nothing is installed here.

A manifest lists every file with its size and SHA-256. A package is accepted only if its folder holds exactly those
files. Rollback protection: the version must be newer than the installed one and the sequence number higher than any
accepted before.
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.licensing import PRODUCT
from core.signed import SignedError, verify

MAX_FILES = 10_000
_VERSION = re.compile(r"(\d{1,5})\.(\d{1,5})\.(\d{1,5})")
# Relative, forward slashes, no empty, dot or dot-dot parts, no drive or stream colon, no Windows-special endings.
_PART = r"(?!\.\.?(?:/|$))[A-Za-z0-9_][A-Za-z0-9 ._-]{0,100}(?<![ .])"
_NAME = re.compile(rf"{_PART}(?:/{_PART}){{0,10}}")
_HASH = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")
TASKS = ("translation", "assistant")
MAX_NOTES = 4000


@dataclass(frozen=True)
class Manifest:
    kind: str
    version: tuple[int, int, int]
    sequence: int
    files: tuple[tuple[str, int, str], ...]
    model: dict[str, Any] | None = None
    notes: str = ""


def _model(value: Any) -> dict[str, Any]:
    """What a model pack says about its model. The id becomes a folder name."""
    if not isinstance(value, dict) or set(value) != {"id", "name", "task", "languages", "ram_mb", "license"}:
        raise SignedError("malformed")
    texts = [value["name"], value["license"], *(value["languages"] if isinstance(value["languages"], list) else [None])]
    if not (isinstance(value["id"], str) and _ID.fullmatch(value["id"]) and value["task"] in TASKS
            and type(value["ram_mb"]) is int and 0 < value["ram_mb"] <= 1_000_000 and len(texts) <= 22
            and all(isinstance(item, str) and 0 < len(item) <= 100 and item.isprintable() for item in texts)):
        raise SignedError("malformed")
    return value


def _notes(value: Any) -> str:
    """What the vendor says about an update, shown before it is installed. Plain text only."""
    if not isinstance(value, str) or len(value) > MAX_NOTES or not value.replace("\n", "").isprintable():
        raise SignedError("malformed")
    return value


def version_tuple(text: Any) -> tuple[int, int, int]:
    match = _VERSION.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise SignedError("malformed")
    return int(match[1]), int(match[2]), int(match[3])


def verify_manifest(
    data: bytes, *, kind: str, installed_version: str, highest_sequence: int,
    keys: Mapping[str, bytes] | None = None,
) -> Manifest:
    """`kind` is "update" or "model-pack"; it is part of what was signed."""
    body = verify(data, kind, keys)
    extra = {"model"} if kind == "model-pack" else {"notes"} & set(body)
    if set(body) != {"product", "version", "sequence", "min_version", "files"} | extra:
        raise SignedError("malformed")
    if body["product"] != PRODUCT:
        raise SignedError("wrong_product")
    version, installed = version_tuple(body["version"]), version_tuple(installed_version)
    sequence, files = body["sequence"], body["files"]
    if type(sequence) is not int or not isinstance(files, list) or not 0 < len(files) <= MAX_FILES:
        raise SignedError("malformed")
    if sequence <= highest_sequence or (kind == "update" and version <= installed):
        raise SignedError("not_newer")
    if installed < version_tuple(body["min_version"]):
        raise SignedError("installed_version_too_old")
    listed = []
    for item in files:
        if not isinstance(item, dict) or set(item) != {"name", "size", "sha256"}:
            raise SignedError("malformed")
        name, size, digest = item["name"], item["size"], item["sha256"]
        if not (isinstance(name, str) and _NAME.fullmatch(name) and type(size) is int and size >= 0
                and isinstance(digest, str) and _HASH.fullmatch(digest)):
            raise SignedError("malformed")
        listed.append((name, size, digest))
    if len({name.lower() for name, _, _ in listed}) != len(listed):
        raise SignedError("malformed")
    model = _model(body["model"]) if "model" in extra else None
    return Manifest(kind, version, sequence, tuple(listed), model, _notes(body["notes"]) if "notes" in extra else "")


def verify_files(manifest: Manifest, folder: Path) -> None:
    """The folder must hold exactly the listed files, unchanged. Links and junctions are refused."""
    present = set()
    for path in folder.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise SignedError("link_in_package")
        if path.is_file():
            present.add(path.relative_to(folder).as_posix())
    if present != {name for name, _, _ in manifest.files}:
        raise SignedError("files_differ")
    for name, size, digest in manifest.files:
        path = folder / name
        if path.stat().st_size != size:
            raise SignedError("files_differ")
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise SignedError("files_differ")
