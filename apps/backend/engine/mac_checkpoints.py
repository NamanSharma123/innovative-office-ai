"""Mac live recovery. Only authenticated, validated, locally generated Office bytes may be restored."""

import hashlib
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.atomic import atomic_output
from core.private_dirs import ensure_private_directory
from engine import mac_documents as office
from engine.validator import Result
from jobs import macos_worker
from jobs.parser_boundary import ParserBoundary, _environment
from jobs.process_runner import python_command
from jobs.registry import JobStopped

_LIMIT = 8388608
_SERVICE = "com.innovativeofficeai.live.recovery.v1"


def key(create: bool) -> bytes:
    return keychain_key(_SERVICE, create)


def keychain_key(service: str, create: bool) -> bytes:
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


def validate(kind: str, payload: bytes) -> None:
    """The worker sees a disposable copy. Only the exact authenticated parent bytes reach LOK."""
    with tempfile.TemporaryDirectory(prefix="office-check-") as folder:
        root = Path(folder).resolve()
        if not ParserBoundary(root).verified(no_children=True):
            raise ValueError("worker unavailable")
        source = root / ("input" + office.EXT[kind])
        source.write_bytes(payload)
        try:
            answer = macos_worker.run(
                python_command("engine.validator_worker"), _environment(root), root,
                {"path": str(source), "allow_macros": False}, 512 * 1024**2,
                threading.Event(), time.monotonic() + 20, lambda _: None,
            )
            result = Result.from_json(answer)
        except (JobStopped, KeyError, TypeError) as exc:
            raise ValueError("worker failed") from exc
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

    def write(self, kind: str, uid: str, payload: bytes) -> None:
        target = self.path(kind, uid)
        if not 0 < len(payload) <= _LIMIT:
            raise ValueError
        exists = target.exists()
        if not exists and len(list(self.folder.glob("*.live"))) >= 20:
            raise RecoveryFull("recovery full")
        if exists:
            self.read(kind, uid)
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(key(not exists)).encrypt(nonce, payload, bytes(target))
        with atomic_output(target, overwrite=exists) as temp:
            temp.write_bytes(nonce + encrypted)

    def read(self, kind: str, uid: str) -> bytes:
        path = self.path(kind, uid)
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
            copies.append({"kind": kind, "document": uid, "modified": int(path.stat().st_mtime * 1000)})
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
