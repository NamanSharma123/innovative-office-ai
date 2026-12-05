"""Password encryption of one file: AES-256-GCM in chunks, the key derived with scrypt.

The original file is only read. The output appears only when complete and never replaces a file. A forgotten password
cannot be recovered. The original suffix is stored in the authenticated header; the content and the name are not.

Layout: magic, 16-byte salt, 7-byte nonce prefix, 1-byte suffix length, suffix; then chunks of up to 64 KiB, each
followed by its tag. A chunk's nonce is prefix + counter + last-chunk flag, so chunks cannot be dropped, reordered or
cut off without detection.
"""

import os
from pathlib import Path
from typing import IO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from core.atomic import atomic_output

SUFFIX = ".ioailock"
MAGIC = b"IOAILK1\x00"
CHUNK = 64 * 1024
TAG = 16
MAX_BYTES = 200 * 1024 * 1024
MIN_PASSWORD = 10
# About 128 MiB of memory for each attempt.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**17, 8, 1


class LockerError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _cipher(password: str, salt: bytes) -> AESGCM:
    derivation = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return AESGCM(derivation.derive(password.encode("utf-8")))


def _chunks(handle: IO[bytes], size: int) -> list[tuple[bytes, bool]]:
    """The remaining content as (chunk, is last)."""
    data = handle.read(MAX_BYTES + MAX_BYTES // CHUNK * TAG + 1)
    parts = [data[start : start + size] for start in range(0, len(data), size)] or [b""]
    return [(part, index == len(parts) - 1) for index, part in enumerate(parts)]


def _nonce(prefix: bytes, counter: int, last: bool) -> bytes:
    return prefix + counter.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def lock(source: Path, target: Path, password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise LockerError("password_too_short")
    if source.stat().st_size > MAX_BYTES:
        raise LockerError("file_too_large")
    salt, prefix = os.urandom(16), os.urandom(7)
    suffix = source.suffix.lower().encode("ascii", "ignore")[:20]
    header = MAGIC + salt + prefix + bytes([len(suffix)]) + suffix
    cipher = _cipher(password, salt)
    with source.open("rb") as handle, atomic_output(target) as temporary, temporary.open("wb") as out:
        out.write(header)
        for counter, (part, last) in enumerate(_chunks(handle, CHUNK)):
            out.write(cipher.encrypt(_nonce(prefix, counter, last), part, header))


def _header(handle: IO[bytes]) -> tuple[bytes, bytes, bytes, str]:
    fixed = handle.read(len(MAGIC) + 16 + 7 + 1)
    if len(fixed) != len(MAGIC) + 24 or not fixed.startswith(MAGIC) or fixed[-1] > 20:
        raise LockerError("not_a_locked_file")
    suffix = handle.read(fixed[-1])
    text = suffix.decode("ascii", "replace")
    if len(suffix) != fixed[-1] or (text and not (text[0] == "." and text[1:].isalnum())):
        raise LockerError("not_a_locked_file")
    salt, prefix = fixed[len(MAGIC) : len(MAGIC) + 16], fixed[len(MAGIC) + 16 : -1]
    return fixed + suffix, salt, prefix, text


def original_suffix(source: Path) -> str:
    """Not yet authenticated: used only to propose a file name."""
    with source.open("rb") as handle:
        return _header(handle)[3]


def unlock(source: Path, target: Path, password: str) -> None:
    if source.stat().st_size > MAX_BYTES + MAX_BYTES // CHUNK * TAG + 100:
        raise LockerError("file_too_large")
    with source.open("rb") as handle:
        header, salt, prefix, _ = _header(handle)
        cipher = _cipher(password, salt)
        # atomic_output publishes only if every chunk is accepted.
        with atomic_output(target) as temporary, temporary.open("wb") as out:
            for counter, (part, last) in enumerate(_chunks(handle, CHUNK + TAG)):
                try:
                    out.write(cipher.decrypt(_nonce(prefix, counter, last), part, header))
                except InvalidTag as error:
                    raise LockerError("wrong_password_or_damaged") from error
