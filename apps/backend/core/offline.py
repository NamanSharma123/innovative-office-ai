"""Licence, update and model-pack import. Everything is read from files the user chose; nothing is downloaded.

Trusted public keys come only from `trusted-keys.json` in the application's own folder (placed by the vendor's build),
never from user data. With no such file nothing can be imported. Imported documents are verified again on every read,
so editing the stored copies gains nothing. The stored dates and sequence numbers deter mistakes, not an owner of the
computer who edits them.

An update is verified and kept aside; core/update_install.py installs it on request. A model pack is
verified and stored; no inference engine is included, so nothing can run it yet.
"""

import base64
import datetime
import json
import shutil
import sys
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core import signed
from core.licensing import License, verify_license
from core.signed import SignedError
from core.updates import Manifest, verify_files, verify_manifest

LICENSE_SUFFIX = ".ioailicense"
MANIFEST_SUFFIX = ".ioaimanifest"
KEY_FILE = "trusted-keys.json"
# The licence feature each model task needs.
TASK_FEATURE = {"translation": "translation", "assistant": "ai"}
MAX_PACKAGE_BYTES = 8 * 1024**3


def load_trusted_keys(application: Path | None) -> int:
    """{"key id": "base64 Ed25519 public key"}. A damaged file configures no key at all."""
    keys: dict[str, bytes] = {}
    if application is not None:
        try:
            raw = (application / KEY_FILE).read_bytes()
            if len(raw) <= 16 * 1024:
                for name, value in json.loads(raw).items():
                    public = base64.b64decode(value, validate=True)
                    if len(public) != 32:
                        raise ValueError("key length")
                    keys[str(name)] = public
        except (OSError, ValueError, TypeError, AttributeError):
            keys = {}
    signed.TRUSTED_KEYS = keys
    return len(keys)


def application_folder() -> Path | None:
    bundled = getattr(sys, "_MEIPASS", None)
    return Path(bundled) if getattr(sys, "frozen", False) and bundled else None


def _folder(data: Path) -> Path:
    folder = data / "offline"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _read_state(data: Path) -> dict[str, Any]:
    try:
        value = json.loads((_folder(data) / "state.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(data: Path, state: Mapping[str, Any]) -> None:
    target = _folder(data) / "state.json"
    temporary = target.with_suffix(".partial")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.replace(target)


def installation_id(data: Path) -> str:
    state = _read_state(data)
    value = state.get("installation_id")
    if not isinstance(value, str) or len(value) != 32:
        value = uuid.uuid4().hex
        _write_state(data, {**state, "installation_id": value})
    return value


def _latest(state: Mapping[str, Any]) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(str(state.get("latest_seen")))
    except ValueError:
        return None


def _check_license(data: Path, content: bytes, today: datetime.date) -> License:
    identifier = installation_id(data)
    return verify_license(content, today=today, installation_id=identifier, latest_seen=_latest(_read_state(data)))


def import_license(data: Path, source: Path, today: datetime.date | None = None) -> License:
    today = today or datetime.date.today()
    content = _read_signed(source)
    result = _check_license(data, content, today)
    (_folder(data) / ("license" + LICENSE_SUFFIX)).write_bytes(content)
    _remember_date(data, today)
    return result


def _remember_date(data: Path, today: datetime.date) -> None:
    state = _read_state(data)
    latest = _latest(state)
    if latest is None or today > latest:
        _write_state(data, {**state, "latest_seen": today.isoformat()})


def current_license(data: Path, today: datetime.date | None = None) -> tuple[License | None, str]:
    """(licence, "") when valid, otherwise (None, why). "none" means nothing was imported."""
    today = today or datetime.date.today()
    try:
        content = (_folder(data) / ("license" + LICENSE_SUFFIX)).read_bytes()
    except OSError:
        return None, "none"
    try:
        result = _check_license(data, content, today)
    except SignedError as error:
        return None, error.code
    _remember_date(data, today)
    return result, ""


def entitled(data: Path, feature: str, today: datetime.date | None = None) -> bool:
    result, _ = current_license(data, today)
    return result is not None and result.allows(feature)


def _read_signed(source: Path) -> bytes:
    with source.open("rb") as handle:
        return handle.read(signed.MAX_BYTES + 1)


def _stage(manifest: Manifest, source: Path, staging: Path) -> None:
    """Copies the listed files, then verifies the copy, so a change during copying is caught."""
    total = sum(size for _, size, _ in manifest.files)
    if total > MAX_PACKAGE_BYTES:
        raise SignedError("package_too_large")
    if total > shutil.disk_usage(staging.parent).free - 512 * 1024**2:
        raise SignedError("not_enough_space")
    # The whole source folder must match too: an extra file means the package is not what was signed.
    verify_files(manifest, source)
    for name, _, _ in manifest.files:
        target = staging / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, target)
    verify_files(manifest, staging)


def _import_package(data: Path, source: Path, kind: str, version: str) -> tuple[Manifest, bytes, Path]:
    """`source` is the manifest; the package's files are in the folder `files` beside it."""
    content = _read_signed(source)
    state = _read_state(data)
    manifest = verify_manifest(
        content, kind=kind, installed_version=version, highest_sequence=int(state.get(f"{kind}_sequence", 0))
    )
    if manifest.model is not None and not entitled(data, TASK_FEATURE[manifest.model["task"]]):
        raise SignedError("not_licensed")
    files = source.parent / "files"
    if not files.is_dir() or files.is_symlink() or files.is_junction():
        raise SignedError("files_differ")
    staging = _folder(data) / f"staging-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        _stage(manifest, files, staging)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return manifest, content, staging


def _publish(data: Path, staging: Path, target: Path, kind: str, manifest: Manifest) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    staging.rename(target)
    _write_state(data, {**_read_state(data), f"{kind}_sequence": manifest.sequence})


def import_update(data: Path, source: Path, version: str) -> Manifest:
    manifest, content, staging = _import_package(data, source, "update", version)
    updates = _folder(data) / "updates"
    shutil.rmtree(updates, ignore_errors=True)
    _publish(data, staging, updates / "files", "update", manifest)
    (updates / ("update" + MANIFEST_SUFFIX)).write_bytes(content)
    return manifest


def staged_update(data: Path) -> dict[str, Any] | None:
    """What the kept update says about itself: version, size in bytes and notes. Signature checked on each reading."""
    try:
        content = (_folder(data) / "updates" / ("update" + MANIFEST_SUFFIX)).read_bytes()
        body = signed.verify(content, "update")
        return {"version": str(body["version"]), "size": sum(int(item["size"]) for item in body["files"]),
                "notes": str(body.get("notes", ""))}
    except (OSError, SignedError, KeyError, TypeError, ValueError):
        return None


def import_model(data: Path, source: Path, version: str) -> Manifest:
    manifest, content, staging = _import_package(data, source, "model-pack", version)
    if manifest.model is None:
        raise SignedError("malformed")
    home = _folder(data) / "models" / manifest.model["id"]
    shutil.rmtree(home, ignore_errors=True)
    _publish(data, staging, home / "files", "model-pack", manifest)
    (home / ("pack" + MANIFEST_SUFFIX)).write_bytes(content)
    return manifest


def installed_models(data: Path) -> list[dict[str, Any]]:
    """Signature checked on each listing; file contents were checked at import."""
    found = []
    root = _folder(data) / "models"
    for home in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            body = signed.verify((home / ("pack" + MANIFEST_SUFFIX)).read_bytes(), "model-pack")
            model = dict(body["model"])
            if model["id"] != home.name:
                continue
        except (OSError, SignedError, KeyError, TypeError, ValueError):
            continue
        found.append({**model, "version": str(body["version"])})
    return found


def remove_model(data: Path, identifier: str) -> bool:
    for model in installed_models(data):
        if model["id"] == identifier:
            shutil.rmtree(_folder(data) / "models" / identifier)
            return True
    return False
