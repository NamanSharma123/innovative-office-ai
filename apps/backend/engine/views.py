"""Engine and document API. The client never sends or receives a path."""

import logging
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.http.response import HttpResponseBase
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.errors import error_response, reason_response, rejection_response
from core.logging_config import log_event
from engine import macro_source, recovery, windows_shell
from engine.adapter import EXTENSIONS
from engine.generate import MAX_BODY, MAX_TITLE, ContentRefused, normalize_content
from engine.macro_policy import current_policy
from engine.service import CREATE_KIND, DocumentRejectedError, EngineService, SessionProblem
from engine.workcopy import SessionError
from jobs import views as job_views
from jobs.manager import QueueFull
from jobs.models import RecentFile
from jobs.recent import file_facts, forget, history, pin, recent_files, record_export, relocate, set_favorite
from jobs.registry import JobFailed

logger = logging.getLogger("ioai.documents")

MAX_DUPLICATE_BYTES = 500 * 1024 * 1024

_service: EngineService | None = None


def set_service(service: EngineService | None) -> None:
    global _service
    _service = service


def current_service() -> EngineService | None:
    return _service


class EngineSerializer(serializers.Serializer[Any]):
    state = serializers.ChoiceField(choices=["available", "missing", "unsupported", "untrusted"])
    version = serializers.CharField(allow_null=True)
    opening_enabled = serializers.BooleanField()
    network_protection = serializers.ChoiceField(
        choices=["protected", "missing", "ineffective", "unknown", "unsupported"]
    )


class CreateSerializer(serializers.Serializer[Any]):
    type = serializers.ChoiceField(choices=sorted(EXTENSIONS))


class CreateResultSerializer(serializers.Serializer[Any]):
    selected = serializers.BooleanField()
    job_id = serializers.CharField(allow_null=True)


class OpenSerializer(serializers.Serializer[Any]):
    recent_id = serializers.IntegerField(required=False, min_value=1)


class OpenResultSerializer(serializers.Serializer[Any]):
    opened = serializers.BooleanField()
    name = serializers.CharField(allow_null=True)
    session_id = serializers.CharField(allow_null=True, required=False)


class SessionSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    name = serializers.CharField()
    suffix = serializers.CharField()
    state = serializers.ChoiceField(choices=["clean", "edited", "conflict", "original_changed", "original_missing"])
    copy_modified = serializers.BooleanField()
    original = serializers.ChoiceField(choices=["unchanged", "modified", "missing"])
    editor_open = serializers.BooleanField()
    macros_bearing = serializers.BooleanField()
    macro_parts = serializers.IntegerField()
    macro_events = serializers.IntegerField()
    macros_signed = serializers.BooleanField()
    opened_at = serializers.CharField()
    saved_back_at = serializers.CharField(allow_null=True)


class SessionActionSerializer(serializers.Serializer[Any]):
    replace_modified_original = serializers.BooleanField(required=False)
    confirm = serializers.BooleanField(required=False)


class SessionResultSerializer(serializers.Serializer[Any]):
    done = serializers.BooleanField()
    result = serializers.CharField(allow_null=True)
    name = serializers.CharField(allow_null=True, required=False)


class RecentSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField()
    opened_at = serializers.DateTimeField()
    pinned = serializers.BooleanField(required=False)
    size = serializers.IntegerField(required=False)
    modified_at = serializers.DateTimeField(required=False)
    missing = serializers.BooleanField(required=False)


class EngineView(GenericAPIView[Any]):
    """Whether a supported LibreOffice installation was found when the application started."""

    serializer_class = EngineSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response(
            {
                "state": _service.engine.state,
                "version": _service.engine.version,
                "opening_enabled": _service.opening_enabled,
                "network_protection": _service.network_protection().state,
            }
        )


def _validated(serializer: type[serializers.Serializer[Any]], request: Request) -> dict[str, Any] | None:
    if not isinstance(request.data, dict):
        return None
    instance = serializer(data=request.data)
    if set(request.data) - set(instance.fields) or not instance.is_valid():
        return None
    return dict(instance.validated_data)


def _ask_target(request: Request, suffix: str) -> Path | HttpResponseBase:
    """The checks shared by operations that make a new file, then the operating system's save dialog.

    Returns the chosen destination, or the response to send instead.
    """
    saver = document_views.save_picker()
    service = _service
    if service is not None and service.engine.state == "available" and not service.network_protection().protected:
        # Before any dialog or file: the editor could not be started safely.
        log_event(logger, "document_refused", logging.WARNING, error_code="network_protection_missing")
        return error_response(request._request, 503)
    if service is None or service.engine.state != "available" or job_views.current_manager() is None or saver is None:
        return error_response(request._request, 503)
    if not document_views.dialog_lock.acquire(blocking=False):
        return error_response(request._request, 429)
    try:
        chosen = saver(suffix)
        if chosen is None:
            return Response({"selected": False, "job_id": None})
        return validate_output_path(chosen, suffix)
    except AccessError as error:
        log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
        return error_response(request._request, 409 if error.code == "target_exists" else 400)
    finally:
        document_views.dialog_lock.release()


class DocumentCreateView(GenericAPIView[Any]):
    """Asks where to save with the operating system dialog, then creates a blank document as a job."""

    serializer_class = CreateResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(CreateSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "office")
        if refused is not None:
            return refused
        target = _ask_target(request, EXTENSIONS[data["type"]])
        if not isinstance(target, Path):
            return target
        manager = job_views.current_manager()
        if manager is None:
            return error_response(request._request, 503)
        try:
            job = manager.submit(CREATE_KIND, {"type": data["type"], "target": str(target)})
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"selected": True, "job_id": job.pk}, status=202)


class GenerateSerializer(serializers.Serializer[Any]):
    title = serializers.CharField(max_length=MAX_TITLE, trim_whitespace=False)
    body = serializers.CharField(max_length=MAX_BODY, trim_whitespace=False, allow_blank=True)


class GenerateDocumentView(GenericAPIView[Any]):
    """Writes the given text into a new DOCX chosen with the operating system dialog."""

    serializer_class = CreateResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(GenerateSerializer, request)
        # DRF would turn a number into text; only real strings are accepted.
        raw: Any = request.data
        if data is None or not all(isinstance(raw.get(key), str) for key in ("title", "body")):
            return error_response(request._request, 400)
        refused = editions.refusal(request, "templates")
        if refused is not None:
            return refused
        try:
            content = normalize_content(raw["title"], raw["body"])
        except ContentRefused:
            return error_response(request._request, 400)
        target = _ask_target(request, ".docx")
        if not isinstance(target, Path):
            return target
        service, manager = _service, job_views.current_manager()
        if service is None or manager is None:
            return error_response(request._request, 503)
        try:
            job = service.submit_generation(manager, content, target)
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"selected": True, "job_id": job.pk}, status=202)


# How a working-copy problem is reported. 409: the situation conflicts with the request and the user must choose.
_SESSION_STATUS = {
    "unknown_session": 404, "original_changed": 409, "original_missing": 409, "macros_would_change": 409,
    "copy_changed": 409, "original_locked": 409, "target_exists": 409, "editor_open": 409,
    "original_changed_while_copying": 409, "save_location_refused": 400, "confirmation_required": 400,
    "invalid_name": 400, "too_many_sessions": 429, "save_failed": 503, "network_protection_missing": 503,
    "unknown_recovery": 404, "discard_failed": 409, "macro_module_unknown": 404, "macro_module_exists": 409,
    "pdf_would_lose_charts": 409,
}


class DocumentOpenView(GenericAPIView[Any]):
    """Opens a recent document, or one chosen in the operating system dialog, in the LibreOffice window."""

    serializer_class = OpenResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(OpenSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        if _service is not None and not _service.opening_enabled:
            # Refused before any dialog is shown or any stored path is read.
            log_event(logger, "document_refused", logging.WARNING, error_code="opening_disabled")
            return error_response(request._request, 403)
        if _service is None or _service.engine.state != "available":
            return error_response(request._request, 503)
        try:
            if "recent_id" in data:
                name, session_id = _service.open_recent(data["recent_id"])
                return Response({"opened": True, "name": name, "session_id": session_id})
            picker = document_views.file_picker()
            if picker is None:
                return error_response(request._request, 503)
            if not document_views.dialog_lock.acquire(blocking=False):
                return error_response(request._request, 429)
            try:
                chosen = picker()
            finally:
                document_views.dialog_lock.release()
            if chosen is None:
                return Response({"opened": False, "name": None})
            session_id = _service.open_in_editor(Path(chosen))
        except SessionProblem as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        except DocumentRejectedError as error:
            log_event(logger, "document_rejected", logging.WARNING, error_code=error.code,
                      count=len(error.finding_codes))
            return rejection_response(request._request, error.reasons)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            if error.code == "network_protection_missing":
                return error_response(request._request, 503)
            return error_response(request._request, 404 if error.code in ("not_found", "unknown_document") else 400)
        except JobFailed as error:
            log_event(logger, "editor_not_started", logging.ERROR, error_code=error.code)
            return error_response(request._request, 503)
        return Response({"opened": True, "name": Path(chosen).name, "session_id": session_id})


class RecentDocumentsView(GenericAPIView[Any]):
    """Recent documents on this computer: names, folder names, sizes and times, never a path."""

    serializer_class = RecentSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response(
            [{"id": item.pk, "name": item.name, "opened_at": item.opened_at.isoformat(),
              **({"pinned": True} if item.pinned else {}), **history(item), **file_facts(item)}
             for item in recent_files()]
        )


class PinSerializer(serializers.Serializer[Any]):
    recent_id = serializers.IntegerField(min_value=1, max_value=2**63-1)
    pinned = serializers.BooleanField()


class RecentPinView(GenericAPIView[Any]):
    serializer_class = PinSerializer

    def post(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        payload = self.get_serializer(data=request.data)
        if not payload.is_valid():
            return error_response(request._request, 400)
        if not pin(**payload.validated_data):
            return error_response(request._request, 409)
        return Response(payload.validated_data)


class FavoriteSerializer(serializers.Serializer[Any]):
    recent_id = serializers.IntegerField(min_value=1, max_value=2**63-1)
    favorite = serializers.BooleanField()


class RecentFavoriteView(GenericAPIView[Any]):
    serializer_class = FavoriteSerializer

    def post(self, request: Request) -> Any:
        data = _validated(FavoriteSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        if _service is None:
            return error_response(request._request, 503)
        if not set_favorite(data["recent_id"], data["favorite"]):
            return error_response(request._request, 409)
        return Response(data)


class RecentChoiceSerializer(serializers.Serializer[Any]):
    recent_id = serializers.IntegerField(min_value=1, max_value=2**63-1)


class RevealResultSerializer(serializers.Serializer[Any]):
    shown = serializers.BooleanField()


class LocateResultSerializer(serializers.Serializer[Any]):
    located = serializers.BooleanField()


class RecentRevealView(GenericAPIView[Any]):
    """Shows a listed document in its folder. The document is not opened."""

    serializer_class = RevealResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(RecentChoiceSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        if _service is None or sys.platform not in ("darwin", "linux", "win32"):
            return error_response(request._request, 503)
        entry = RecentFile.objects.filter(pk=data["recent_id"]).first()
        if entry is None:
            return error_response(request._request, 404)
        try:
            path = validate_document_path(str(entry.path))
            # -R selects the file and never opens it; on Linux its folder opens. The validated path is absolute, so it
            # cannot be an option.
            if sys.platform == "win32":
                windows_shell.show_in_folder(path)
            else:
                show = ["/usr/bin/open", "-R", str(path)] if sys.platform == "darwin" else [
                    "/usr/bin/xdg-open", str(path.parent)]
                subprocess.run(show, check=True, timeout=10,  # noqa: S603
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return error_response(request._request, 404 if error.code == "not_found" else 400)
        except (OSError, subprocess.SubprocessError):
            return error_response(request._request, 503)
        return Response({"shown": True})


class RecentLocateView(GenericAPIView[Any]):
    """The user picks where a listed document is now. Only the list changes; the file is not read or opened."""

    serializer_class = LocateResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(RecentChoiceSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        picker = document_views.file_picker()
        if _service is None or picker is None:
            return error_response(request._request, 503)
        entry = RecentFile.objects.filter(pk=data["recent_id"]).first()
        if entry is None:
            return error_response(request._request, 404)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
        finally:
            document_views.dialog_lock.release()
        if chosen is None:
            return Response({"located": False})
        try:
            # The same type as before: a list entry never turns into another kind of document.
            path = validate_document_path(chosen, (Path(str(entry.path)).suffix.lower(),))
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return error_response(request._request, 400)
        if not relocate(data["recent_id"], path):
            return error_response(request._request, 404)
        return Response({"located": True})


class DuplicateResultSerializer(serializers.Serializer[Any]):
    saved = serializers.BooleanField()
    name = serializers.CharField(allow_null=True)


class RecentDuplicateView(GenericAPIView[Any]):
    """Copies a listed document to a new file the user names. The bytes are copied, not opened or read as a document."""

    serializer_class = DuplicateResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(RecentChoiceSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        saver = document_views.save_picker()
        if _service is None or saver is None:
            return error_response(request._request, 503)
        entry = RecentFile.objects.filter(pk=data["recent_id"]).first()
        if entry is None:
            return error_response(request._request, 404)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            source = validate_document_path(str(entry.path))
            if source.stat().st_size > MAX_DUPLICATE_BYTES:
                return reason_response(request._request, 413, "file_too_large")
            chosen = saver(source.suffix.lower())
            if chosen is None:
                return Response({"saved": False, "name": None})
            target = validate_output_path(chosen, source.suffix.lower())
            with atomic_output(target) as temporary:
                shutil.copyfile(source, temporary)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            status = {"target_exists": 409, "not_found": 404}.get(error.code, 400)
            return reason_response(request._request, status, error.code)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        finally:
            document_views.dialog_lock.release()
        record_export(target)
        return Response({"saved": True, "name": target.name})


class ForgetSerializer(serializers.Serializer[Any]):
    recent_id = serializers.IntegerField(required=False, min_value=1)
    confirm = serializers.BooleanField(required=False)


class ForgetResultSerializer(serializers.Serializer[Any]):
    removed = serializers.IntegerField()


class RecentForgetView(GenericAPIView[Any]):
    """Removes entries from the recent list. Clearing all of it needs confirmation. Files are not touched."""

    serializer_class = ForgetSerializer

    def post(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        payload = self.get_serializer(data=request.data)
        if not payload.is_valid():
            return error_response(request._request, 400)
        recent_id = payload.validated_data.get("recent_id")
        if recent_id is None and payload.validated_data.get("confirm") is not True:
            return error_response(request._request, 400)
        return Response({"removed": forget(recent_id)})


class SessionListView(GenericAPIView[Any]):
    """Working copies of documents, including any with unsaved changes after a restart (recovery)."""

    serializer_class = SessionSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response([{
            "id": item.id, "name": item.name, "suffix": item.suffix, "state": item.state,
            "copy_modified": item.copy_modified, "original": item.original, "editor_open": item.editor_open,
            "macros_bearing": item.macros_bearing, "macro_parts": item.macro_parts,
            "macro_events": item.macro_events, "macros_signed": item.macros_signed, "opened_at": item.opened_at,
            "saved_back_at": item.saved_back_at,
        } for item in _service.sessions()])


_ACTIONS = frozenset({"save-back", "save-as", "export-pdf", "reopen", "discard"})


class SessionActionView(GenericAPIView[Any]):
    """An explicit action on one working copy. Nothing here happens on its own."""

    serializer_class = SessionResultSerializer

    def post(self, request: Request, session_id: str, action: str) -> Any:
        if action not in _ACTIONS:
            return error_response(request._request, 404)
        data = _validated(SessionActionSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        service = _service
        if service is None or service.engine.state != "available":
            return error_response(request._request, 503)
        try:
            return self._run(request, service, session_id, action, data)
        except SessionProblem as error:
            log_event(logger, "session_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        except DocumentRejectedError as error:
            count = len(error.finding_codes)
            log_event(logger, "document_rejected", logging.WARNING, error_code=error.code, count=count)
            return rejection_response(request._request, error.reasons)
        except AccessError as error:
            log_event(logger, "session_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        except JobFailed as error:
            log_event(logger, "editor_not_started", logging.ERROR, error_code=error.code)
            return error_response(request._request, 503)

    def _run(self, request: Request, service: EngineService, session_id: str, action: str, data: dict[str, Any]) -> Any:
        if action == "save-back":
            result = service.save_back(session_id, data.get("replace_modified_original", False))
            return Response({"done": result == "saved", "result": result})
        if action == "reopen":
            service.reopen_session(session_id)
            return Response({"done": True, "result": "reopened"})
        if action == "discard":
            service.discard_session(session_id, data.get("confirm", False))
            return Response({"done": True, "result": "discarded"})
        # save-as and export-pdf: ask where, with the operating-system dialog, then write a new file
        suffix = next((item.suffix for item in service.sessions() if item.id == session_id), None)
        if suffix is None:
            return reason_response(request._request, 404, "unknown_session")
        if action == "export-pdf":
            service.check_exportable(session_id)
            suffix = ".pdf"
        saver = document_views.save_picker()
        if saver is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = saver(suffix)
        finally:
            document_views.dialog_lock.release()
        if chosen is None:
            return Response({"done": False, "result": "cancelled"})
        write = service.export_session_pdf if action == "export-pdf" else service.save_as
        written = write(session_id, Path(chosen))
        return Response({"done": True, "result": "saved", "name": written.name})


class MacroPartSerializer(serializers.Serializer[Any]):
    name = serializers.CharField()
    kind = serializers.CharField()
    size = serializers.IntegerField()
    sha256 = serializers.CharField()


class MacroInventorySerializer(serializers.Serializer[Any]):
    bearing = serializers.BooleanField()
    events = serializers.IntegerField()
    signed = serializers.BooleanField()
    parts = MacroPartSerializer(many=True)


class MacroModeSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    available = serializers.BooleanField()
    reasons = serializers.ListField(child=serializers.CharField())


class MacroPolicySerializer(serializers.Serializer[Any]):
    mode = serializers.CharField()
    execution_enabled = serializers.BooleanField()
    modes = MacroModeSerializer(many=True)
    gate = serializers.DictField(child=serializers.CharField())


class MacroPolicyView(GenericAPIView[Any]):
    """The macro security policy and the real reasons macro execution is off. Read-only: nothing here can enable it."""

    serializer_class = MacroPolicySerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        policy = current_policy(_service.network_protection().state)
        return Response({
            "mode": policy.mode, "execution_enabled": policy.execution_enabled, "gate": policy.gate,
            "modes": [
                {"id": m.id, "title": m.label, "description": m.description, "available": m.available,
                 "reasons": list(m.reasons)}
                for m in policy.modes
            ],
        })


class SessionMacrosView(GenericAPIView[Any]):
    """Macro Manager data for one working copy: what it carries. Never executed."""

    serializer_class = MacroInventorySerializer

    def get(self, request: Request, session_id: str) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        try:
            return Response(_service.workcopies.macro_inventory(session_id))
        except SessionError:
            return error_response(request._request, 404)


class RecoveryItemSerializer(serializers.Serializer[Any]):
    set_id = serializers.CharField()
    name = serializers.CharField()
    suffix = serializers.CharField()
    size = serializers.IntegerField()
    preserved_at = serializers.CharField()


class RecoveryListView(GenericAPIView[Any]):
    """Unsaved work that LibreOffice left behind when it ended unexpectedly. Names and sizes only."""

    serializer_class = RecoveryItemSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response([asdict(item) for item in recovery.list_items(_service.editor_profiles)])


class RecoveryActionSerializer(serializers.Serializer[Any]):
    set_id = serializers.CharField(max_length=64)
    name = serializers.CharField(max_length=255, required=False, trim_whitespace=False)
    confirm = serializers.BooleanField(required=False)


class RecoveryActionView(GenericAPIView[Any]):
    """Saves one recovered document under a new name, or discards a recovery set after confirmation."""

    serializer_class = SessionResultSerializer

    def post(self, request: Request, action: str) -> Any:
        if action not in ("save", "discard"):
            return error_response(request._request, 404)
        data = _validated(RecoveryActionSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        if _service is None:
            return error_response(request._request, 503)
        profiles = _service.editor_profiles
        try:
            if action == "discard":
                recovery.discard(profiles, data["set_id"], confirm=data.get("confirm", False))
                return Response({"done": True, "result": "discarded"})
            source = recovery.find(profiles, data["set_id"], data.get("name", ""))
            saver = document_views.save_picker()
            if saver is None:
                return error_response(request._request, 503)
            if not document_views.dialog_lock.acquire(blocking=False):
                return error_response(request._request, 429)
            try:
                chosen = saver(source.suffix.lower())
            finally:
                document_views.dialog_lock.release()
            if chosen is None:
                return Response({"done": False, "result": "cancelled"})
            written = recovery.export(profiles, data["set_id"], source.name, Path(chosen))
        except recovery.RecoveryError as error:
            log_event(logger, "recovery_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        return Response({"done": True, "result": "saved", "name": written.name})


class MacroModuleSerializer(serializers.Serializer[Any]):
    library = serializers.CharField()
    module = serializers.CharField()


class MacroSourceSerializer(serializers.Serializer[Any]):
    library = serializers.CharField(max_length=31)
    module = serializers.CharField(max_length=31)
    # DRF removes declared fields from the class, so these names do not replace its attributes.
    source = serializers.CharField(  # type: ignore[assignment]
        max_length=macro_source.MAX_SOURCE_CHARS, trim_whitespace=False, allow_blank=True
    )
    create = serializers.BooleanField(required=False)  # type: ignore[assignment]


class SessionModulesView(GenericAPIView[Any]):
    """The Basic modules of one OpenDocument working copy, as text. Nothing is ever executed."""

    serializer_class = MacroModuleSerializer

    def get(self, request: Request, session_id: str) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        try:
            found = macro_source.list_modules(_service.workcopies.copy_path(session_id))
        except SessionError:
            return error_response(request._request, 404)
        except macro_source.MacroSourceError as error:
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        return Response([{"library": library, "module": module} for library, module in found])

    def post(self, request: Request, session_id: str) -> Any:
        """Writes a module into the WORKING COPY only. The original can then be reached only through Save As."""
        data = _validated(MacroSourceSerializer, request)
        raw: Any = request.data
        if data is None or not isinstance(raw.get("source"), str):
            return error_response(request._request, 400)
        refused = editions.refusal(request, "macros")
        if refused is not None:
            return refused
        if _service is None:
            return error_response(request._request, 503)
        try:
            if _service.workcopies.summary(session_id).editor_open:
                return reason_response(request._request, 409, "editor_open")
            macro_source.write_module(
                _service.workcopies.copy_path(session_id), data["library"], data["module"], data["source"],
                create=data.get("create", False),
            )
        except SessionError:
            return error_response(request._request, 404)
        except macro_source.MacroSourceError as error:
            log_event(logger, "macro_edit_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        return Response({"done": True, "result": "saved"})


class MacroReadSerializer(serializers.Serializer[Any]):
    library = serializers.CharField(max_length=31)
    module = serializers.CharField(max_length=31)


class SessionModuleReadView(GenericAPIView[Any]):
    """The text of one Basic module, to show it. A POST so that module names never appear in an address."""

    serializer_class = MacroSourceSerializer

    def post(self, request: Request, session_id: str) -> Any:
        data = _validated(MacroReadSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        if _service is None:
            return error_response(request._request, 503)
        try:
            source = macro_source.read_module(
                _service.workcopies.copy_path(session_id), data["library"], data["module"]
            )
        except SessionError:
            return error_response(request._request, 404)
        except macro_source.MacroSourceError as error:
            return reason_response(request._request, _SESSION_STATUS.get(error.code, 400), error.code)
        return Response({**data, "source": source})
