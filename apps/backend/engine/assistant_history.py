"""Saved conversations, encrypted for the current OS account. Attached documents are never stored, only their names."""

import contextlib
import json
import logging
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any

from core import dpapi
from core.atomic import atomic_output
from core.logging_config import log_event
from core.private_dirs import ensure_private_directory

logger = logging.getLogger("ioai.assistant")

_MAC_SERVICE = "com.innovativeofficeai.assistant.history.v1"


def _seal(path: Path, data: bytes) -> bytes:
    if sys.platform != "darwin":
        return dpapi.protect(data)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from engine.mac_checkpoints import keychain_key

    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(keychain_key(_MAC_SERVICE, True)).encrypt(nonce, data, bytes(path))


def _open(path: Path, data: bytes) -> bytes:
    if sys.platform != "darwin":
        return dpapi.unprotect(data)
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from engine.mac_checkpoints import keychain_key

    try:
        return AESGCM(keychain_key(_MAC_SERVICE, False)).decrypt(data[:12], data[12:], bytes(path))
    except InvalidTag as error:
        raise ValueError("invalid history") from error


MAX_CONVERSATIONS = 100
MAX_TURNS = 60
# Above the largest conversation that can be written (every turn full, three bytes to a Hindi letter), so that a
# saved conversation is never too big to read back and then be replaced.
MAX_FILE_BYTES = 16 * 1024 * 1024
_ID = re.compile(r"[0-9a-f]{32}")


class History:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._lock = threading.Lock()

    @staticmethod
    def new_id() -> str:
        return secrets.token_hex(16)

    def _path(self, conversation: str) -> Path:
        if not _ID.fullmatch(conversation):
            raise KeyError(conversation)
        return self.folder / f"{conversation}.bin"

    def read(self, conversation: str) -> dict[str, Any] | None:
        """None if there is no such conversation or it cannot be decrypted by this account."""
        try:
            path = self._path(conversation)
            if path.stat().st_size > MAX_FILE_BYTES:
                return None
            found = json.loads(_open(path, path.read_bytes()))
        except (KeyError, OSError, ValueError):
            return None
        return found if isinstance(found, dict) and isinstance(found.get("turns"), list) else None

    def _write(self, conversation: str, found: dict[str, Any]) -> None:
        ensure_private_directory(self.folder)
        sealed = _seal(self._path(conversation), json.dumps(found, ensure_ascii=False).encode("utf-8"))
        # The old copy stays until the new one is complete.
        with atomic_output(self._path(conversation), overwrite=True) as temporary:
            temporary.write_bytes(sealed)

    def append(self, conversation: str, turn: dict[str, Any], *, replace_last: bool = False) -> bool:
        """False if it could not be saved. The answer is still shown; only the history is missing."""
        with self._lock:
            try:
                found = self.read(conversation)
                if found is None:
                    if self._path(conversation).exists():
                        return False
                    found = {"title": turn["user"][:80], "turns": []}
                if replace_last and found["turns"]:
                    found["turns"].pop()
                found["turns"] = [*found["turns"], turn][-MAX_TURNS:]
                found["updated"] = time.time()
                self._write(conversation, found)
                self._prune()
            except (OSError, ValueError, KeyError):
                log_event(logger, "assistant_history_not_saved", logging.WARNING)
                return False
        return True

    def _files(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        found = [path for path in self.folder.glob("*.bin") if _ID.fullmatch(path.stem) and not path.is_symlink()]
        return sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)

    def _prune(self) -> None:
        for old in self._files()[MAX_CONVERSATIONS:]:
            with contextlib.suppress(OSError):
                old.unlink()

    def listed(self) -> list[dict[str, Any]]:
        with self._lock:
            result = []
            for path in self._files():
                found = self.read(path.stem)
                if found is not None:
                    result.append({
                        "id": path.stem, "title": str(found.get("title", ""))[:80],
                        "updated": float(found.get("updated", 0)),
                    })
        return result

    def delete(self, conversation: str) -> bool:
        with self._lock:
            try:
                self._path(conversation).unlink()
            except (KeyError, OSError):
                return False
        return True

    def clear(self) -> int:
        with self._lock:
            removed = 0
            for path in self._files():
                with contextlib.suppress(OSError):
                    path.unlink()
                    removed += 1
        return removed
