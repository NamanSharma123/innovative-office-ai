"""Secure Locker vault: files kept encrypted in one folder under one password.

Only established primitives are used, nothing of our own design: scrypt turns the password into a master key (the same
cost as the single-file locker), HKDF-SHA256 turns the master key into a separate key for every item and for the list
of items, and AES-256-GCM encrypts in chunks exactly as `core.locker` does, so chunks cannot be dropped, reordered or
cut off without detection. The list of items (names, sizes, a SHA-256 of each file for the integrity check) is itself
encrypted: the folder shows random names and sizes only. The password is never stored; a forgotten password cannot be
recovered. Python cannot erase a key from memory with certainty; locking drops the reference and the process holds
no copy on disk.

Folder layout: vault.meta (salt and a password check), index.ioaivault (encrypted list), items/<random>.ioaiitem, and
only if the user asked for it, device.ioaivault: the master key encrypted under a random key that the operating
system's key store holds. With it, this computer's signed-in user can open the vault without the password.
"""

import hashlib
import json
import os
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from core.atomic import atomic_output
from core.locker import CHUNK, MAX_BYTES, MIN_PASSWORD, SCRYPT_N, SCRYPT_P, SCRYPT_R, TAG, LockerError, _chunks, _nonce

META, INDEX, ITEMS, DEVICE = "vault.meta", "index.ioaivault", "items", "device.ioaivault"
META_MAGIC, INDEX_MAGIC, ITEM_MAGIC = b"IOAIVM1\x00", b"IOAIVX1\x00", b"IOAIVI1\x00"
DEVICE_MAGIC = b"IOAIVD1\x00"
CHECK = b"ioai-vault-password-check"
MAX_ITEMS = 500
MAX_NAME = 200
IDLE_CHOICES = (1, 5, 15, 30)             # minutes of inactivity before the vault locks itself
DEFAULT_IDLE_MINUTES = 5
FAILURES_BEFORE_WAIT = 5                  # then 30 s, 60 s, ... before the next try (on top of the scrypt cost)
WAIT_STEP_SECONDS = 30


def _master(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P).derive(password.encode("utf-8"))


def _derived(master: bytes, salt: bytes, purpose: bytes) -> AESGCM:
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"ioai-vault-" + purpose).derive(master))


class Vault:
    def __init__(self, folder: Path, clock: Callable[[], float] = time.monotonic) -> None:
        self.folder = folder
        self._clock = clock
        self._key: bytes | None = None
        self._index: dict[str, Any] = {"items": {}, "idle_minutes": DEFAULT_IDLE_MINUTES}
        self._last = 0.0
        self._failures = 0
        self._blocked_until = 0.0

    # --- state ---------------------------------------------------------------------------------------------------

    def exists(self) -> bool:
        return (self.folder / META).is_file() and (self.folder / INDEX).is_file()

    @property
    def idle_seconds(self) -> int:
        return int(self._index["idle_minutes"]) * 60

    def unlocked(self) -> bool:
        if self._key is not None and self._clock() - self._last > self.idle_seconds:
            self.lock()
        return self._key is not None

    def count(self) -> int:
        """Items held; asking does not count as using the vault, so polling cannot keep it unlocked."""
        return len(self._index["items"]) if self._key is not None else 0

    def seconds_left(self) -> int:
        return max(0, int(self.idle_seconds - (self._clock() - self._last))) if self.unlocked() else 0

    def retry_after(self) -> int:
        return max(0, int(self._blocked_until - self._clock()) + 1) if self._blocked_until > self._clock() else 0

    def lock(self) -> None:
        self._key = None
        self._index = {"items": {}, "idle_minutes": DEFAULT_IDLE_MINUTES}

    def _need(self) -> bytes:
        if not self.unlocked() or self._key is None:
            raise LockerError("vault_locked")
        self._last = self._clock()
        return self._key

    # --- create and unlock -------------------------------------------------------------------------------------------

    def create(self, password: str) -> None:
        if self.exists():
            raise LockerError("vault_exists")
        if len(password) < MIN_PASSWORD:
            raise LockerError("password_too_short")
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.folder / ITEMS).mkdir(exist_ok=True, mode=0o700)
        salt, nonce = os.urandom(16), os.urandom(12)
        master = _master(password, salt)
        header = META_MAGIC + salt + nonce
        with atomic_output(self.folder / META) as temporary:
            temporary.write_bytes(header + AESGCM(master).encrypt(nonce, CHECK, header))
        self._key, self._last = master, self._clock()
        self._index = {"items": {}, "idle_minutes": DEFAULT_IDLE_MINUTES}
        self._write_index(master)

    def unlock(self, password: str) -> None:
        if not self.exists():
            raise LockerError("no_vault")
        if self.retry_after():
            raise LockerError("too_many_attempts")
        raw = (self.folder / META).read_bytes()
        size = len(META_MAGIC) + 16 + 12
        if len(raw) < size + TAG or not raw.startswith(META_MAGIC):
            raise LockerError("vault_damaged")
        header, salt, nonce = raw[:size], raw[len(META_MAGIC) : len(META_MAGIC) + 16], raw[size - 12 : size]
        master = _master(password, salt)
        try:
            if AESGCM(master).decrypt(nonce, raw[size:], header) != CHECK:
                raise InvalidTag
        except InvalidTag as error:
            self._failures += 1
            if self._failures >= FAILURES_BEFORE_WAIT:
                self._blocked_until = self._clock() + WAIT_STEP_SECONDS * (self._failures - FAILURES_BEFORE_WAIT + 1)
            raise LockerError("wrong_password") from error
        self._failures, self._blocked_until = 0, 0.0
        self._index = self._read_index(master)
        self._key, self._last = master, self._clock()

    # --- unlocking with a key from the operating system's key store (off until the user turns it on) ---

    def remembered(self) -> bool:
        return (self.folder / DEVICE).is_file()

    def remember(self, device_key: bytes) -> None:
        """The vault must be open: only someone who gave the password can turn this on."""
        master = self._need()
        nonce = os.urandom(12)
        header = DEVICE_MAGIC + nonce
        with atomic_output(self.folder / DEVICE, overwrite=True) as temporary:
            temporary.write_bytes(header + AESGCM(device_key).encrypt(nonce, master, header))

    def stop_remembering(self) -> None:
        (self.folder / DEVICE).unlink(missing_ok=True)

    def unlock_with(self, device_key: bytes) -> None:
        if not self.exists():
            raise LockerError("no_vault")
        size = len(DEVICE_MAGIC) + 12
        try:
            raw = (self.folder / DEVICE).read_bytes()
        except FileNotFoundError as error:
            raise LockerError("keychain_off") from error
        header = raw[:size]
        try:
            if not header.startswith(DEVICE_MAGIC) or len(raw) != size + 32 + TAG:
                raise InvalidTag
            master = AESGCM(device_key).decrypt(header[-12:], raw[size:], header)
        except InvalidTag as error:
            raise LockerError("keychain_refused") from error
        self._index = self._read_index(master)
        self._key, self._last = master, self._clock()

    # --- the encrypted list ----------------------------------------------------------------------------------------

    def _write_index(self, master: bytes) -> None:
        salt, nonce = os.urandom(16), os.urandom(12)
        header = INDEX_MAGIC + salt + nonce
        body = json.dumps(self._index, ensure_ascii=False).encode("utf-8")
        with atomic_output(self.folder / INDEX, overwrite=True) as temporary:
            temporary.write_bytes(header + _derived(master, salt, b"index").encrypt(nonce, body, header))

    def _read_index(self, master: bytes) -> dict[str, Any]:
        raw = (self.folder / INDEX).read_bytes()
        size = len(INDEX_MAGIC) + 16 + 12
        if len(raw) < size + TAG or not raw.startswith(INDEX_MAGIC):
            raise LockerError("vault_damaged")
        header, salt, nonce = raw[:size], raw[len(INDEX_MAGIC) : len(INDEX_MAGIC) + 16], raw[size - 12 : size]
        try:
            loaded = json.loads(_derived(master, salt, b"index").decrypt(nonce, raw[size:], header))
        except (InvalidTag, ValueError) as error:
            raise LockerError("vault_damaged") from error
        if not isinstance(loaded, dict) or not isinstance(loaded.get("items"), dict):
            raise LockerError("vault_damaged")
        if loaded.get("idle_minutes") not in IDLE_CHOICES:
            loaded["idle_minutes"] = DEFAULT_IDLE_MINUTES
        return loaded

    # --- items -------------------------------------------------------------------------------------------------------

    def listing(self) -> list[dict[str, Any]]:
        self._need()
        rows = [
            {"id": key, "name": item["name"], "size": item["size"], "added": item["added"]}
            for key, item in self._index["items"].items()
        ]
        return sorted(rows, key=lambda row: (str(row["name"]).casefold(), str(row["id"])))

    def add(self, source: Path, name: str) -> str:
        master = self._need()
        if len(self._index["items"]) >= MAX_ITEMS:
            raise LockerError("vault_full")
        if source.stat().st_size > MAX_BYTES:
            raise LockerError("file_too_large")
        item_id = secrets.token_hex(16)
        salt, prefix = os.urandom(16), os.urandom(7)
        header = ITEM_MAGIC + salt + prefix
        cipher = _derived(master, salt, b"item")
        digest, size = hashlib.sha256(), 0
        target = self.folder / ITEMS / f"{item_id}.ioaiitem"
        with source.open("rb") as handle, atomic_output(target) as temporary, temporary.open("wb") as out:
            out.write(header)
            for counter, (part, last) in enumerate(_chunks(handle, CHUNK)):
                digest.update(part)
                size += len(part)
                out.write(cipher.encrypt(_nonce(prefix, counter, last), part, header))
        self._index["items"][item_id] = {
            "name": name[:MAX_NAME], "size": size, "sha256": digest.hexdigest(), "added": int(time.time()),
        }
        try:
            self._write_index(master)
        except OSError:
            del self._index["items"][item_id]
            target.unlink(missing_ok=True)
            raise
        return item_id

    def _item(self, item_id: str) -> dict[str, Any]:
        item = self._index["items"].get(item_id)
        if not isinstance(item, dict):
            raise LockerError("unknown_item")
        return item

    def _stream(self, item_id: str, master: bytes, sink: Callable[[bytes], None]) -> None:
        """Decrypts one item chunk by chunk into `sink`; any change to the file is refused."""
        path = self.folder / ITEMS / f"{item_id}.ioaiitem"
        try:
            with path.open("rb") as handle:
                size = len(ITEM_MAGIC) + 16 + 7
                header = handle.read(size)
                if len(header) != size or not header.startswith(ITEM_MAGIC):
                    raise LockerError("vault_damaged")
                salt, prefix = header[len(ITEM_MAGIC) : len(ITEM_MAGIC) + 16], header[-7:]
                cipher = _derived(master, salt, b"item")
                for counter, (part, last) in enumerate(_chunks(handle, CHUNK + TAG)):
                    try:
                        sink(cipher.decrypt(_nonce(prefix, counter, last), part, header))
                    except InvalidTag as error:
                        raise LockerError("integrity_failed") from error
        except FileNotFoundError as error:
            raise LockerError("item_missing") from error

    def export(self, item_id: str, target: Path) -> None:
        """Writes the decrypted file only if it is complete and equals the SHA-256 recorded when it was added."""
        master = self._need()
        item = self._item(item_id)
        digest = hashlib.sha256()
        with atomic_output(target) as temporary, temporary.open("wb") as out:
            def sink(data: bytes) -> None:
                digest.update(data)
                out.write(data)

            self._stream(item_id, master, sink)
            if digest.hexdigest() != item["sha256"]:
                raise LockerError("integrity_failed")

    def verify(self, item_id: str) -> None:
        """Reads the whole item and checks it, writing nothing."""
        master = self._need()
        item = self._item(item_id)
        digest = hashlib.sha256()
        self._stream(item_id, master, digest.update)
        if digest.hexdigest() != item["sha256"]:
            raise LockerError("integrity_failed")

    def remove(self, item_id: str) -> None:
        master = self._need()
        self._item(item_id)
        removed = self._index["items"].pop(item_id)
        try:
            self._write_index(master)
        except OSError:
            self._index["items"][item_id] = removed
            raise
        (self.folder / ITEMS / f"{item_id}.ioaiitem").unlink(missing_ok=True)

    def set_idle_minutes(self, minutes: int) -> None:
        master = self._need()
        if minutes not in IDLE_CHOICES:
            raise LockerError("invalid_setting")
        self._index["idle_minutes"] = minutes
        self._write_index(master)
