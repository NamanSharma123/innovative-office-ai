"""Private working copies of existing documents, with explicit, safe save-back (ADR 0003, owner decision 2026-12-02).

The editor never opens the user's original. It opens a private copy that this module made, checked and recorded:

- The copy is made in one pass that also hashes the bytes; the original's size and modification time are read before
  and after, so a file that changes while it is copied is refused. The hash is the file's identity.
- The copy is validated (isolated, bounded) before the editor sees it, so the bytes checked are the bytes opened.
- **Save back is an explicit action.** It refuses if the original was changed or removed by someone else since it was
  copied (conflict), unless the user explicitly chooses to replace it, and then the externally modified version is kept
  as a backup. It validates the edited copy again, refuses if the macros of the document would change or disappear
  (never silent removal), copies to a temporary file beside the original, checks the hash, and replaces atomically.
- **Save As** writes a validated copy to a new file and never replaces an existing one.
- A session survives a restart; unsaved work stays recoverable until the user explicitly discards it.

Not covered: the instant between the last identity check and the operating-system replace (a file changed in that
instant is replaced; the previous version of the original is always backed up first). File attributes and the access
list of the original are those of a new file in its folder after a replace.
"""

import builtins
import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.private_dirs import ensure_private_directory
from engine.validator import DEFAULT_LIMITS, Finding, Limits, Result, validate_file, validate_isolated

MANIFEST = "manifest.json"
MAX_SESSIONS = 25
MAX_BACKUPS = 3
SESSION_NAME = re.compile(r"session-[0-9a-f]{32}")
_CHUNK = 1024 * 1024
_SAFE_FILE_NAME = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,200}")


class SessionError(Exception):
    """Carries only a fixed code, never a path."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SessionRejected(SessionError):
    """The validator refused the document (on opening) or the edited copy (on saving)."""

    def __init__(self, result: Result) -> None:
        super().__init__("document_rejected")
        self.result = result


@dataclass(frozen=True)
class Summary:
    id: str
    name: str
    suffix: str
    state: str  # clean | edited | conflict | original_changed | original_missing
    copy_modified: bool
    original: str  # unchanged | modified | missing
    editor_open: bool
    macros_bearing: bool
    macro_parts: int
    macro_events: int
    macros_signed: bool
    opened_at: str
    saved_back_at: str | None


def _hash_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _macro_signature(macros: dict[str, Any]) -> tuple[Any, ...]:
    """What must stay the same for macros to count as preserved: every part's name and bytes, and the events."""
    return (
        tuple((part["name"], part["sha256"]) for part in macros.get("parts", [])), int(macros.get("events", 0)),
        tuple(tuple(binding) for binding in macros.get("bindings", [])),
    )


def _remove_tree(folder: Path) -> None:
    """LibreOffice lock files can be hidden or read-only."""
    def clear(function: Callable[[str], object], path: str, _: object) -> None:
        with contextlib.suppress(OSError):
            os.chmod(path, stat.S_IWRITE)  # noqa: PTH101
            function(path)

    shutil.rmtree(folder, onexc=clear)


class WorkCopies:
    def __init__(self, root: Path, limits: Limits = DEFAULT_LIMITS, isolated: bool = True) -> None:
        self.root = ensure_private_directory(root)
        self.limits = limits
        self.isolated = isolated

    # --- storage -------------------------------------------------------------------------------------------------

    def _folder(self, session_id: str) -> Path:
        if not SESSION_NAME.fullmatch(session_id):
            raise SessionError("unknown_session")
        folder = self.root / session_id
        if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
            raise SessionError("unknown_session")
        return folder

    def _read(self, session_id: str) -> dict[str, Any]:
        try:
            data = json.loads((self._folder(session_id) / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SessionError("unknown_session") from error
        if not isinstance(data, dict) or data.get("version") != 1:
            raise SessionError("unknown_session")
        return data

    def _write(self, session_id: str, data: dict[str, Any]) -> None:
        folder = self._folder(session_id)
        descriptor, name = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=folder)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        Path(name).replace(folder / MANIFEST)

    def copy_path(self, session_id: str) -> Path:
        data = self._read(session_id)
        return self._folder(session_id) / "working" / str(data["copy"]["name"])

    def copy_sha256(self, session_id: str) -> str:
        return str(self._read(session_id)["copy"]["opened_sha256"])

    def macro_inventory(self, session_id: str) -> dict[str, Any]:
        """What the document carries, as recorded when it was copied. Container facts only; nothing is run."""
        macros = self._read(session_id).get("macros", {})
        return {
            "bearing": bool(macros.get("bearing")), "events": int(macros.get("events", 0)),
            "signed": bool(macros.get("signed")),
            "parts": [
                {"name": str(part["name"]), "kind": str(part["kind"]), "size": int(part["size"]),
                 "sha256": str(part["sha256"])}
                for part in macros.get("parts", [])
            ],
        }

    def original_path(self, session_id: str) -> Path:
        return Path(self._read(session_id)["original"]["path"])

    # --- opening -------------------------------------------------------------------------------------------------

    def open(self, source: Path) -> str:
        """Copies, checks and records. Returns the session id. Raises SessionRejected or SessionError."""
        if len(self.session_ids()) >= MAX_SESSIONS:
            raise SessionError("too_many_sessions")
        name = source.name
        if not _SAFE_FILE_NAME.fullmatch(name):
            raise SessionError("invalid_name")
        session_id = "session-" + secrets.token_hex(16)
        folder = ensure_private_directory(self.root / session_id)
        try:
            working = ensure_private_directory(folder / "working")
            copy = working / name
            before = source.stat()
            digest = hashlib.sha256()
            copied = 0
            with source.open("rb") as origin, copy.open("xb") as target:
                while chunk := origin.read(_CHUNK):
                    copied += len(chunk)
                    if copied > self.limits.file_bytes:
                        raise SessionRejected(Result(findings=[Finding("too_large")]))
                    digest.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            after = source.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or copied != after.st_size:
                raise SessionError("original_changed_while_copying")
            result = (
                validate_isolated(copy, folder, self.limits, allow_macros=True)
                if self.isolated else validate_file(copy, self.limits, True)
            )
            if not result.accepted:
                raise SessionRejected(result)
            if result.sha256 != digest.hexdigest():
                raise SessionError("copy_changed")
            copy_stat = copy.stat()
            self._write(session_id, {
                "version": 1, "id": session_id, "opened_at": _now(), "saved_back_at": None,
                "original": {
                    "path": str(source), "name": name, "suffix": source.suffix.lower(), "size": after.st_size,
                    "mtime_ns": after.st_mtime_ns, "sha256": digest.hexdigest(),
                },
                "copy": {
                    "name": name, "opened_sha256": digest.hexdigest(), "size": copy_stat.st_size,
                    "mtime_ns": copy_stat.st_mtime_ns,
                },
                "macros": result.macros,
            })
        except BaseException:
            # Whatever went wrong, nothing is left behind and the original was only read.
            self._discard_folder(folder)
            raise
        return session_id

    def _discard_folder(self, folder: Path) -> None:
        if folder.parent == self.root and SESSION_NAME.fullmatch(folder.name):
            _remove_tree(folder)

    # --- state ---------------------------------------------------------------------------------------------------

    def session_ids(self) -> list[str]:
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return []  # no folder yet (or unreadable): there are no sessions, and listing must not fail
        return sorted(
            entry.name for entry in entries
            if SESSION_NAME.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink()
        )

    def _original_state(self, data: dict[str, Any]) -> str:
        path = Path(data["original"]["path"])
        try:
            info = path.stat()
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "modified"
        if (info.st_size, info.st_mtime_ns) == (data["original"]["size"], data["original"]["mtime_ns"]):
            return "unchanged"
        try:
            return "unchanged" if _hash_file(path) == data["original"]["sha256"] else "modified"
        except OSError:
            return "modified"

    def _copy_modified(self, session_id: str, data: dict[str, Any]) -> bool:
        copy = self._folder(session_id) / "working" / data["copy"]["name"]
        try:
            info = copy.stat()
        except OSError:
            return True
        if (info.st_size, info.st_mtime_ns) == (data["copy"]["size"], data["copy"]["mtime_ns"]):
            return False
        return bool(_hash_file(copy) != data["copy"]["opened_sha256"])

    def summary(self, session_id: str) -> Summary:
        data = self._read(session_id)
        folder = self._folder(session_id)
        original = self._original_state(data)
        modified = self._copy_modified(session_id, data)
        if original == "missing":
            state = "original_missing"
        elif modified and original == "modified":
            state = "conflict"
        elif modified:
            state = "edited"
        elif original == "modified":
            state = "original_changed"
        else:
            state = "clean"
        macros = data.get("macros", {})
        return Summary(
            id=session_id, name=data["original"]["name"], suffix=data["original"]["suffix"], state=state,
            copy_modified=modified, original=original,
            editor_open=(folder / "working" / f".~lock.{data['copy']['name']}#").exists(),
            macros_bearing=bool(macros.get("bearing")), macro_parts=len(macros.get("parts", [])),
            macro_events=int(macros.get("events", 0)), macros_signed=bool(macros.get("signed")),
            opened_at=data["opened_at"], saved_back_at=data.get("saved_back_at"),
        )

    def list(self) -> list[Summary]:
        found = []
        for session_id in self.session_ids():
            with contextlib.suppress(SessionError):
                found.append(self.summary(session_id))
        return found

    # --- saving --------------------------------------------------------------------------------------------------

    def _check_edited_copy(self, session_id: str, data: dict[str, Any]) -> Result:
        folder = self._folder(session_id)
        copy = folder / "working" / data["copy"]["name"]
        result = (
            validate_isolated(copy, folder, self.limits, allow_macros=True)
            if self.isolated else validate_file(copy, self.limits, True)
        )
        if not result.accepted:
            raise SessionRejected(result)
        return result

    def validate_copy(self, session_id: str) -> Result:
        """Validates the working copy as it is now (used before it is opened again)."""
        return self._check_edited_copy(session_id, self._read(session_id))

    def save_back(self, session_id: str, *, replace_modified_original: bool = False) -> str:
        """Replaces the original with the edited copy. Returns "saved" or "nothing_to_save".

        Raises SessionError: original_missing, original_changed (a conflict; nothing was written),
        macros_would_change, copy_changed, original_locked, save_failed; or SessionRejected.
        """
        data = self._read(session_id)
        folder = self._folder(session_id)
        if not self._copy_modified(session_id, data):
            return "nothing_to_save"
        original = Path(data["original"]["path"])
        # The recorded path is not trusted: it must still be a real file reached without links or reparse points.
        if not original.exists():
            raise SessionError("original_missing")
        try:
            if validate_document_path(str(original)) != original:
                raise SessionError("original_changed")
        except AccessError as error:
            raise SessionError("original_changed") from error
        state = self._original_state(data)
        if state == "missing":
            raise SessionError("original_missing")
        if state == "modified" and not replace_modified_original:
            raise SessionError("original_changed")
        result = self._check_edited_copy(session_id, data)
        if _macro_signature(result.macros) != _macro_signature(data.get("macros", {})):
            raise SessionError("macros_would_change")
        copy = folder / "working" / data["copy"]["name"]
        backups = ensure_private_directory(folder / "backups")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = backups / f"{stamp}-{'modified-' if state == 'modified' else ''}{original.name}"
        try:
            shutil.copy2(original, backup)
            backup_sha256 = _hash_file(backup)
        except OSError as error:
            raise SessionError("save_failed") from error
        temporary: Path | None = None
        try:
            descriptor, name = tempfile.mkstemp(prefix=".ioai-", suffix=".partial", dir=original.parent)
            temporary = Path(name)
            digest = hashlib.sha256()
            with os.fdopen(descriptor, "wb") as target, copy.open("rb") as source:
                while chunk := source.read(_CHUNK):
                    digest.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            if digest.hexdigest() != result.sha256:
                raise SessionError("copy_changed")
            # The identity of the original is checked again immediately before it is replaced.
            if self._original_state(data) != state:
                raise SessionError("original_changed")
            # What is about to be replaced must be exactly what was backed up (nobody saved in between).
            if _hash_file(original) != backup_sha256:
                raise SessionError("original_changed")
            try:
                temporary.replace(original)
            except PermissionError as error:
                raise SessionError("original_locked") from error
            temporary = None
        except OSError as error:
            raise SessionError("save_failed") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        info = original.stat()
        copy_info = copy.stat()
        data["original"].update(size=info.st_size, mtime_ns=info.st_mtime_ns, sha256=result.sha256)
        data["copy"].update(opened_sha256=result.sha256, size=copy_info.st_size, mtime_ns=copy_info.st_mtime_ns)
        data["saved_back_at"] = _now()
        self._write(session_id, data)
        for old in sorted(backups.iterdir())[:-MAX_BACKUPS]:
            old.unlink(missing_ok=True)
        return "saved"

    def save_as(self, session_id: str, target: Path) -> Path:
        """Writes a validated copy to a NEW file. An existing file is never replaced."""
        data = self._read(session_id)
        result = self._check_edited_copy(session_id, data)
        copy = self._folder(session_id) / "working" / data["copy"]["name"]
        from core.document_access import AccessError

        try:
            checked = validate_output_path(str(target), data["original"]["suffix"])
        except AccessError as error:
            raise SessionError(error.code if error.code == "target_exists" else "save_location_refused") from error
        digest = hashlib.sha256()
        try:
            with atomic_output(checked) as partial, copy.open("rb") as source, partial.open("wb") as destination:
                while chunk := source.read(_CHUNK):
                    digest.update(chunk)
                    destination.write(chunk)
                if digest.hexdigest() != result.sha256:
                    raise SessionError("copy_changed")
        except FileExistsError as error:
            raise SessionError("target_exists") from error
        except OSError as error:
            raise SessionError("save_failed") from error
        return checked

    # --- ending --------------------------------------------------------------------------------------------------

    def discard(self, session_id: str, *, confirm: bool) -> None:
        """Deletes the session, including unsaved changes. Needs explicit confirmation and a closed editor."""
        if confirm is not True:
            raise SessionError("confirmation_required")
        if self.summary(session_id).editor_open:
            raise SessionError("editor_open")
        self._discard_folder(self._folder(session_id))

    def prune_clean(self, older_than_seconds: float = 24 * 3600) -> int:
        """Removes sessions with no changes and no open editor. Sessions holding edits are never removed here."""
        folders = self.prunable(older_than_seconds)
        for folder in folders:
            self._discard_folder(folder)
        return len(folders)

    def prunable(self, older_than_seconds: float = 24 * 3600) -> builtins.list[Path]:
        """The session folders `prune_clean` would remove."""
        found: builtins.list[Path] = []
        for session_id in self.session_ids():
            try:
                summary = self.summary(session_id)
                folder = self._folder(session_id)
            except SessionError:
                continue
            idle = time.time() - folder.stat().st_mtime > older_than_seconds
            # A session holding a backup of someone else's version is kept: that backup is user data (review 4, NEW-5).
            holds_their_version = any(path.name.split("-", 1)[-1].startswith("modified-") or "-modified-" in path.name
                                      for path in (folder / "backups").glob("*"))
            if summary.state == "clean" and not summary.editor_open and idle and not holds_their_version:
                found.append(folder)
        return found
