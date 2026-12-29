"""Autosave snapshots and crash recovery for documents open in the embedded editors.

While a document has unsaved changes the application keeps a snapshot of it in a private folder. A snapshot is a copy
the editor wrote with its own "store a copy" command: it never changes the document, its Save destination or the file
the person opened. After a crash, a forced end or a normal exit with unsaved work, the next run finds the snapshots of
sessions that are no longer alive and offers them for recovery or discard. Nothing is parsed, opened or executed here.

Trust: a snapshot is offered for recovery only if it carries a seal: an HMAC-SHA256, under a key that Windows data
protection keeps for this account, over its file digest, size, origin, title, time and its place in the store. This is
provenance (it was written by this installation, for this slot) and integrity (it has not changed since); it never
replaces the validation that every restored snapshot goes through afterwards. A snapshot without a valid seal (changed,
planted, copied from another place or account, written by an older build) is untrusted: it is not offered, not opened
and not deleted for that reason. Where no key can be had, nothing is offered.

Layout: <root>/<owner>/owner.json and <root>/<owner>/<document>/{meta.json, snap-<n><suffix>}. A snapshot is complete
only when meta.json names it with its size and SHA-256; meta.json is replaced atomically after the snapshot file is
written, so an interrupted write leaves the previous snapshot intact. Retention is bounded by age, count and bytes.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import stat
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

from core.atomic import atomic_output
from core.logging_config import log_event
from core.private_dirs import ensure_private_directory

logger = logging.getLogger(__name__)

SUFFIXES = {".docx", ".xlsx", ".pptx"}
MAX_SNAPSHOT_BYTES = 200 * 1024 * 1024
MAX_SETS = 30
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_AGE_DAYS = 14
_META_LIMIT = 8192
_OWNER = re.compile(r"o[0-9]{1,10}-[0-9a-f]{8}")
_DOCUMENT = re.compile(r"doc-[0-9a-f]{16}")
_ITEM = re.compile(r"(o[0-9]{1,10}-[0-9a-f]{8})\.(doc-[0-9a-f]{16})")
_SNAPSHOT = re.compile(r"snap-[0-9]{1,9}\.(docx|xlsx|pptx)")
_ORIGINS = ("new", "opened")


class AutosaveError(Exception):
    """Carries only a fixed code, never a path."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Item:
    """What a person is shown about one recoverable document. No content: nothing is parsed to make a preview."""

    id: str
    kind: str
    title: str
    saved_at: str
    size: int
    origin: str
    source_name: str
    # What the seal vouched for. Kept for the checks after restore; never shown.
    sha256: str = ""


class Seal:
    """HMAC-SHA256 over a snapshot's description, under a key only this account can recover."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("seal key size")
        self._key = key

    @staticmethod
    def _message(owner: str, document: str, meta: dict[str, Any]) -> bytes:
        names = ("version", "file", "sha256", "size", "title", "origin", "source_name", "saved_at")
        described = {"owner": owner, "document": document, **{name: meta[name] for name in names}}
        return json.dumps(described, sort_keys=True, separators=(",", ":")).encode()

    def sign(self, owner: str, document: str, meta: dict[str, Any]) -> str:
        return hmac.new(self._key, self._message(owner, document, meta), hashlib.sha256).hexdigest()

    def check(self, owner: str, document: str, meta: dict[str, Any]) -> bool:
        tag = meta.get("seal")
        if meta.get("version") != 2 or not isinstance(tag, str) or not re.fullmatch(r"[0-9a-f]{64}", tag):
            return False
        return hmac.compare_digest(self.sign(owner, document, meta), tag)


_KEY_FILE = "seal.key"
_KEY_PURPOSE = b"innovative-office-ai:recovery-seal:v1"


def windows_seal(root: Path) -> Seal | None:
    """The seal of this Windows account: a random key kept under Windows data protection. None where that is not
    available (other systems, a failure): recovery then stays closed rather than trusting unsealed snapshots."""
    if sys.platform != "win32":
        return None
    from core import dpapi

    try:
        ensure_private_directory(root)
        path = root / _KEY_FILE
        if path.is_file() and not _link(path):
            key = dpapi.unprotect(path.read_bytes()[:4096], _KEY_PURPOSE)
        else:
            key = secrets.token_bytes(32)
            with atomic_output(path, overwrite=False) as temporary:
                temporary.write_bytes(dpapi.protect(key, _KEY_PURPOSE))
        return Seal(key)
    except (OSError, ValueError):
        return None


def _link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _kind(suffix: str) -> str:
    return {".docx": "writer", ".xlsx": "sheets", ".pptx": "slides"}[suffix]


class AutosaveStore:
    def __init__(self, root: Path, seal_factory: Callable[[Path], Seal | None] = windows_seal) -> None:
        self.root = root
        self.owner = f"o{os.getpid()}-{secrets.token_hex(4)}"
        self._sequence = 0
        self._ready = False
        self._seal_factory = seal_factory
        self._seal: Seal | None = None
        self._seal_tried = False

    def _sealer(self) -> Seal | None:
        if not self._seal_tried:
            self._seal_tried = True
            self._seal = self._seal_factory(self.root)
        return self._seal

    def _trusted(self, owner: str, document: str, meta: dict[str, Any]) -> bool:
        seal = self._sealer()
        return seal is not None and seal.check(owner, document, meta)

    # --- writing ------------------------------------------------------------------------------------------------

    def _prepare(self) -> Path:
        folder = self.root / self.owner
        if not self._ready:
            ensure_private_directory(self.root)
            ensure_private_directory(folder)
            created = psutil.Process().create_time()
            (folder / "owner.json").write_text(json.dumps({"pid": os.getpid(), "created": created}), encoding="utf-8")
            self._ready = True
        return folder

    def write(
        self, document: str, source: Path, *, title: str, origin: str, source_name: str = "",
    ) -> str:
        """Stores a snapshot of `source` (a file the editor wrote). Returns its SHA-256. Replaces this document's
        previous snapshot only after the new one is complete."""
        if not _DOCUMENT.fullmatch(document) or origin not in _ORIGINS:
            raise AutosaveError("bad_request")
        suffix = source.suffix.lower()
        if suffix not in SUFFIXES:
            raise AutosaveError("bad_suffix")
        info = source.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or _link(source):
            raise AutosaveError("special_file")
        if info.st_size > MAX_SNAPSHOT_BYTES:
            raise AutosaveError("too_large")
        folder = self._prepare() / document
        ensure_private_directory(folder)
        previous = self._read_meta(folder)
        self._sequence += 1
        name = f"snap-{self._sequence}{suffix}"
        digest = hashlib.sha256()
        size = 0
        target = folder / name
        with source.open("rb") as reader, target.open("wb") as writer:
            opened = os.fstat(reader.fileno())
            if opened.st_nlink != 1 or not os.path.samestat(opened, info):
                target.unlink(missing_ok=True)
                raise AutosaveError("special_file")
            while chunk := reader.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_SNAPSHOT_BYTES:
                    writer.close()
                    target.unlink(missing_ok=True)
                    raise AutosaveError("too_large")
                digest.update(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        meta: dict[str, Any] = {
            "version": 2, "file": name, "sha256": digest.hexdigest(), "size": size, "title": title[:120],
            "origin": origin, "source_name": source_name[:120],
            "saved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        seal = self._sealer()
        if seal is not None:
            meta["seal"] = seal.sign(self.owner, document, meta)
        with atomic_output(folder / "meta.json", overwrite=True) as temporary:
            temporary.write_text(json.dumps(meta), encoding="utf-8")
        if previous is not None and previous["file"] != name:
            (folder / previous["file"]).unlink(missing_ok=True)
        self.enforce_limits()
        return str(meta["sha256"])

    def forget(self, document: str) -> None:
        """The document was saved or closed on purpose: its snapshot is not needed any more."""
        if _DOCUMENT.fullmatch(document):
            self._remove_tree(self.root / self.owner / document)

    # --- reading ------------------------------------------------------------------------------------------------

    @staticmethod
    def _read_meta(folder: Path) -> dict[str, Any] | None:
        try:
            if _link(folder) or not folder.is_dir():
                return None
            with (folder / "meta.json").open("rb") as handle:
                data = json.loads(handle.read(_META_LIMIT + 1)[:_META_LIMIT])
            name, digest, size = data["file"], data["sha256"], data["size"]
            valid = (
                data.get("version") in (1, 2) and isinstance(name, str) and _SNAPSHOT.fullmatch(name)
                and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
                and isinstance(size, int) and not isinstance(size, bool) and 0 <= size <= MAX_SNAPSHOT_BYTES
                and data.get("origin") in _ORIGINS and isinstance(data.get("title"), str)
                and isinstance(data.get("source_name"), str) and isinstance(data.get("saved_at"), str)
            )
            if not valid:
                return None
            file = folder / name
            if _link(file) or not file.is_file() or file.stat().st_size != size:
                return None
            return dict(data)
        except (OSError, ValueError, KeyError, RecursionError, TypeError):
            return None

    @staticmethod
    def _alive(owner: Path) -> bool:
        try:
            data = json.loads((owner / "owner.json").read_text(encoding="utf-8")[:512])
            pid, created = data["pid"], float(data["created"])
            return bool(psutil.pid_exists(pid) and abs(psutil.Process(pid).create_time() - created) < 2.0)
        except (OSError, ValueError, KeyError, TypeError, psutil.Error):
            return False

    def _owners(self) -> list[Path]:
        try:
            return sorted(p for p in self.root.iterdir() if _OWNER.fullmatch(p.name) and p.is_dir() and not _link(p))
        except OSError:
            return []

    def _documents(self, owner: Path) -> list[Path]:
        try:
            return sorted(p for p in owner.iterdir() if _DOCUMENT.fullmatch(p.name))
        except OSError:
            return []

    def recoverable(self) -> list[Item]:
        """Snapshots of sessions that are no longer running, newest first."""
        found: list[Item] = []
        for owner in self._owners():
            if owner.name == self.owner or self._alive(owner):
                continue
            for folder in self._documents(owner):
                meta = self._read_meta(folder)
                if meta is not None and self._trusted(owner.name, folder.name, meta):
                    found.append(Item(
                        f"{owner.name}.{folder.name}", _kind(Path(meta["file"]).suffix), meta["title"],
                        meta["saved_at"], meta["size"], meta["origin"], meta["source_name"], meta["sha256"],
                    ))
        return sorted(found, key=lambda item: item.saved_at, reverse=True)[:MAX_SETS]

    def untrusted_count(self) -> int:
        """How many snapshots of ended sessions are structurally readable but carry no valid seal. They are kept
        (until the normal age limit), never offered and never opened."""
        count = 0
        for owner in self._owners():
            if owner.name == self.owner or self._alive(owner):
                continue
            for folder in self._documents(owner):
                meta = self._read_meta(folder)
                if meta is not None and not self._trusted(owner.name, folder.name, meta):
                    count += 1
        return count

    def get(self, item_id: str) -> tuple[Item, Path]:
        """The snapshot file of one recoverable item, after its SHA-256 was checked."""
        match = _ITEM.fullmatch(item_id)
        if not match:
            raise AutosaveError("unknown_recovery")
        owner, document = match.groups()
        if owner == self.owner or self._alive(self.root / owner):
            raise AutosaveError("unknown_recovery")
        folder = self.root / owner / document
        meta = self._read_meta(folder)
        if meta is None:
            raise AutosaveError("unknown_recovery")
        if not self._trusted(owner, document, meta):
            log_event(logger, "recovery_untrusted", logging.WARNING)
            raise AutosaveError("recovery_untrusted")
        path = folder / meta["file"]
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != meta["sha256"]:
            raise AutosaveError("recovery_damaged")
        item = Item(item_id, _kind(path.suffix), meta["title"], meta["saved_at"], meta["size"], meta["origin"],
                    meta["source_name"], meta["sha256"])
        return item, path

    def discard(self, item_id: str) -> None:
        match = _ITEM.fullmatch(item_id)
        if not match:
            raise AutosaveError("unknown_recovery")
        owner, document = match.groups()
        if owner == self.owner or self._alive(self.root / owner) or not (self.root / owner / document).is_dir():
            raise AutosaveError("unknown_recovery")
        self._remove_tree(self.root / owner / document)
        self._tidy(self.root / owner)

    # --- cleanup ------------------------------------------------------------------------------------------------

    @staticmethod
    def _remove_tree(folder: Path) -> None:
        if _link(folder):
            return
        with contextlib.suppress(OSError):
            shutil.rmtree(folder)

    def _tidy(self, owner: Path) -> None:
        """Removes a dead session's folder once it holds no document."""
        if owner.name != self.owner and not self._documents(owner) and not self._alive(owner):
            self._remove_tree(owner)

    def enforce_limits(self, now: float | None = None) -> None:
        """Bounded storage: old snapshots, too many snapshots and too many bytes are removed, oldest first. Snapshots of
        a session that is still running are counted but never removed for age."""
        now = time.time() if now is None else now
        entries: list[tuple[float, int, Path, bool]] = []
        for owner in self._owners():
            live = owner.name == self.owner or self._alive(owner)
            documents = self._documents(owner)
            for folder in documents:
                meta = self._read_meta(folder)
                if meta is None:
                    if not live:
                        self._remove_tree(folder)  # unreadable or incomplete, and nobody can finish it
                    continue
                try:
                    modified = (folder / "meta.json").stat().st_mtime
                except OSError:
                    continue
                entries.append((modified, int(meta["size"]), folder, live))
            if not live:
                self._tidy(owner)
        entries.sort()
        total = sum(size for _, size, _, _ in entries)
        count = len(entries)
        for modified, size, folder, live in entries:
            too_old = now - modified > MAX_AGE_DAYS * 86400 and not live
            if too_old or ((count > MAX_SETS or total > MAX_TOTAL_BYTES) and not live):
                self._remove_tree(folder)
                count -= 1
                total -= size
        log_event(logger, "autosave_limits", logging.DEBUG, sets=count, bytes=total)

    def close_session(self, keep: set[str]) -> None:
        """At a normal exit: documents that were saved or closed on purpose are removed, those in `keep` stay."""
        folder = self.root / self.owner
        for document in self._documents(folder):
            if document.name not in keep:
                self._remove_tree(document)
        if not self._documents(folder):
            self._remove_tree(folder)


def describe(item: Item) -> dict[str, Any]:
    shown = asdict(item)
    shown.pop("sha256", None)
    return shown
