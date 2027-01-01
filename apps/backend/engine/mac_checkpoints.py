"""Mac live recovery. Only authenticated, validated, locally generated Office bytes may be restored."""

import contextlib
import hashlib
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core import dpapi
from core.atomic import atomic_output
from core.private_dirs import ensure_private_directory
from engine import mac_documents as office
from engine.validator import Result
from jobs import linux_worker, macos_worker
from jobs.parser_boundary import sandbox_verified, worker_environment
from jobs.process_runner import python_command
from jobs.registry import JobStopped

_LIMIT = 8388608
VERSIONS = 5                  # earlier states kept for each document
_ALL_VERSIONS = 40            # and for all documents together
VERSION_GAP_SECONDS = 300     # autosave runs every few seconds; a kept version should be worth going back to
_SERVICE = "com.innovativeofficeai.live.recovery.v1"


def key(create: bool) -> bytes:
    return keychain_key(_SERVICE, create)


def _key_file(service: str, create: bool) -> bytes:
    """Linux has no key store that is always there, so the key lies beside the copies, for this account only. It shows
    that a copy is ours and unchanged. It does not hide the copies from another program of the same person. On Windows
    the file is also encrypted for this account (DPAPI), so a copied or stolen disk does not give the key away."""
    from django.conf import settings

    target = ensure_private_directory(Path(settings.IOAI_DATA_DIR) / "keys", check_contents=True) / f"{service}.key"
    if create and not target.exists():
        with contextlib.suppress(FileExistsError), atomic_output(target) as temp:
            raw = secrets.token_bytes(32)
            temp.write_bytes(dpapi.protect(raw, service.encode()) if sys.platform == "win32" else raw)
    try:
        found = office.read(target, 32 if sys.platform != "win32" else 4096)
        if sys.platform == "win32":
            found = dpapi.unprotect(found, service.encode())
    except OSError as error:
        raise ValueError("key unavailable") from error
    if len(found) != 32:
        raise ValueError("key unavailable")
    return found


def keychain_key(service: str, create: bool) -> bytes:
    if sys.platform != "darwin":
        return _key_file(service, create)
    import Security as sec
    from Foundation import NSData

    query = {sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service,
             sec.kSecAttrAccount: "local-office"}
    status, value = sec.SecItemCopyMatching({**query, sec.kSecReturnData: True}, None)
    if status == sec.errSecItemNotFound and create:
        raw = secrets.token_bytes(32)
        status, _ = sec.SecItemAdd({**query, sec.kSecValueData: NSData.dataWithBytes_length_(raw, 32)}, None)
        if status in (0, sec.errSecDuplicateItem):
            return keychain_key(service, False)
    if status or value is None or len(bytes(value)) != 32:
        raise ValueError("key unavailable")
    return bytes(value)


def forget_keychain_key(service: str) -> None:
    if sys.platform != "darwin":
        from django.conf import settings

        (Path(settings.IOAI_DATA_DIR) / "keys" / f"{service}.key").unlink(missing_ok=True)
        return
    import Security as sec

    sec.SecItemDelete({sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service,
                       sec.kSecAttrAccount: "local-office"})


def validate(kind: str, payload: bytes) -> None:
    """The worker sees a disposable copy. Only the exact authenticated parent bytes reach LOK."""
    with tempfile.TemporaryDirectory(prefix="office-check-") as folder:
        root = Path(folder).resolve()
        if sys.platform == "win32":
            from engine.validator import validate_isolated

            source = root / ("input" + office.EXT[kind])
            source.write_bytes(payload)
            _accept(validate_isolated(source, root), payload)
            return
        if not sandbox_verified(root):
            raise ValueError("worker unavailable")
        source = root / ("input" + office.EXT[kind])
        source.write_bytes(payload)
        try:
            answer = (linux_worker if sys.platform == "linux" else macos_worker).run(
                python_command("engine.validator_worker"), worker_environment(root), root,
                {"path": str(source), "allow_macros": False}, 512 * 1024**2,
                threading.Event(), time.monotonic() + 20, lambda _: None,
            )
            result = Result.from_json(answer)
        except (JobStopped, KeyError, TypeError) as exc:
            raise ValueError("worker failed") from exc
        _accept(result, payload)


def _accept(result: Result, payload: bytes) -> None:
    if not result.accepted or result.kind != "ooxml" or result.sha256 != hashlib.sha256(payload).hexdigest():
        raise ValueError("invalid document")


class RecoveryFull(ValueError):
    """A new session would exceed the retained checkpoint limit."""


class Store:
    def __init__(self, root: Path):
        self.folder = ensure_private_directory(root / "live-recovery", check_contents=True)

    def path(self, kind: str, uid: str) -> Path:
        if kind not in office.KINDS or not re.fullmatch("[0-9a-f]{32}", uid):
            raise ValueError
        return self.folder / f"{kind}-{uid}.live"

    def _version(self, kind: str, uid: str, moment: int) -> Path:
        if type(moment) is not int or not 0 < moment < 10**14:
            raise ValueError
        return self.path(kind, uid).with_suffix(f".{moment}.version")

    def versions(self, kind: str, uid: str) -> list[int]:
        """When each earlier state was saved, in milliseconds, newest first."""
        found = [re.fullmatch(r"[a-z]+-[0-9a-f]{32}\.(\d{1,14})\.version", path.name)
                 for path in self.folder.glob(f"{self.path(kind, uid).stem}.*.version")]
        return sorted((int(match[1]) for match in found if match), reverse=True)

    def _keep_version(self, kind: str, uid: str, payload: bytes) -> None:
        """The state about to be replaced becomes a version, unless one was kept a short while ago."""
        moment = int(self.path(kind, uid).stat().st_mtime * 1000)
        kept = self.versions(kind, uid)
        if kept and moment - kept[0] < VERSION_GAP_SECONDS * 1000:
            return
        target = self._version(kind, uid, moment)
        nonce = secrets.token_bytes(12)
        with atomic_output(target, overwrite=True) as temp:
            temp.write_bytes(nonce + AESGCM(key(False)).encrypt(nonce, payload, bytes(target)))
        for old in self.versions(kind, uid)[VERSIONS:]:
            self._version(kind, uid, old).unlink(missing_ok=True)
        everything = sorted(self.folder.glob("*.version"), key=lambda path: int(path.name.split(".")[1]))
        for path in everything[:-_ALL_VERSIONS]:
            path.unlink(missing_ok=True)

    def read_version(self, kind: str, uid: str, moment: int) -> bytes:
        return self._open(self._version(kind, uid, moment))

    def remove(self, kind: str, uid: str) -> None:
        """Deletes a copy the user picked, with its earlier versions."""
        self.read(kind, uid)
        for moment in self.versions(kind, uid):
            self._version(kind, uid, moment).unlink(missing_ok=True)
        self.path(kind, uid).unlink()

    def expire(self, days: int, keep: set[str]) -> int:
        """Deletes copies older than the user's limit. Documents open now (`keep`) are left alone."""
        if days <= 0:
            return 0
        limit = time.time() - days * 86400
        removed = 0
        for path in self.folder.glob("*.live"):
            kind, _, uid = path.stem.partition("-")
            if uid in keep or path.stat().st_mtime >= limit:
                continue
            for moment in self.versions(kind, uid):
                self._version(kind, uid, moment).unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            removed += 1
        return removed

    def write(self, kind: str, uid: str, payload: bytes) -> None:
        target = self.path(kind, uid)
        if not 0 < len(payload) <= _LIMIT:
            raise ValueError
        exists = target.exists()
        if not exists and len(list(self.folder.glob("*.live"))) >= 20:
            raise RecoveryFull("recovery full")
        if exists and (previous := self.read(kind, uid)) != payload:
            self._keep_version(kind, uid, previous)
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(key(not exists)).encrypt(nonce, payload, bytes(target))
        with atomic_output(target, overwrite=exists) as temp:
            temp.write_bytes(nonce + encrypted)

    def read(self, kind: str, uid: str) -> bytes:
        return self._open(self.path(kind, uid))

    def _open(self, path: Path) -> bytes:
        data = office.read(path, _LIMIT + 28)
        try:
            return AESGCM(key(False)).decrypt(data[:12], data[12:], bytes(path))
        except InvalidTag as exc:
            raise ValueError("damaged recovery") from exc

    def list_copies(self) -> dict[str, Any]:
        copies = []
        blocked = 0
        for path in sorted(self.folder.glob("*.live"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            kind, _, uid = path.stem.partition("-")
            try:
                self.read(kind, uid)
            except (OSError, ValueError):
                blocked += 1
                continue
            copies.append({"kind": kind, "document": uid, "modified": int(path.stat().st_mtime * 1000),
                           "versions": self.versions(kind, uid)})
        return {"result": "ok", "copies": copies, "blocked": blocked}

    def receipt(self, kind: str, payload: bytes, *, issue: bool) -> None:
        """Remember only encrypted fingerprints of local exports, never paths or customer content."""
        target = self.folder / "exports.index"
        cipher = AESGCM(key(issue))
        entries = []
        if target.exists():
            raw = office.read(target, 16384)
            try:
                entries = cipher.decrypt(raw[:12], raw[12:], bytes(target)).splitlines()
            except InvalidTag as exc:
                raise ValueError from exc
        entry = kind.encode() + b"-" + hashlib.sha256(payload).hexdigest().encode()
        if not issue:
            if entry not in entries:
                raise ValueError
            return
        nonce = secrets.token_bytes(12)
        updated = [entry, *(e for e in entries if e != entry)][:100]
        with atomic_output(target, overwrite=target.exists()) as temp:
            temp.write_bytes(nonce + cipher.encrypt(nonce, b"\n".join(updated), bytes(target)))
