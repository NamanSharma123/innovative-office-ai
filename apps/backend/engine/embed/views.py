"""API of the document edited inside the application window (ADR 0009). The page sends rectangles and the names of
allowlisted commands; it never sends or receives a path, a window handle or a process id."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.errors import error_response, reason_response, rejection_response
from core.logging_config import log_event
from engine import views as engine_views
from engine.autosave import describe
from engine.embed import registry
from engine.embed.host import MAX_COORDINATE, Region, RegionError
from engine.embed.manager import (
    COMMANDS,
    DocumentRefused,
    EditorBusy,
    EditorProblem,
    EditorRefused,
    EmbeddedEditors,
    Picker,
)
from engine.embed.session import KINDS

logger = logging.getLogger("ioai.embed")


def recent_path(identifier: int) -> Path | None:
    from jobs.models import RecentFile

    entry = RecentFile.objects.filter(pk=identifier).first()
    return None if entry is None else Path(str(entry.path))
_manager: EmbeddedEditors | None = None
_manager_lock = threading.Lock()


def current_manager() -> EmbeddedEditors | None:
    global _manager
    service = engine_views.current_service()
    if service is None:
        return None
    with _manager_lock:
        if _manager is None:
            _manager = EmbeddedEditors(service, registry.shell_handle)
        return _manager


def reset_manager() -> None:
    """For tests and for the end of the application: closes any document and forgets the manager."""
    global _manager
    with _manager_lock:
        manager, _manager = _manager, None
    if manager is not None:
        manager.shutdown()


class RegionSerializer(serializers.Serializer[Any]):
    x = serializers.FloatField(min_value=0, max_value=MAX_COORDINATE)
    y = serializers.FloatField(min_value=0, max_value=MAX_COORDINATE)
    width = serializers.FloatField(min_value=0, max_value=MAX_COORDINATE)
    height = serializers.FloatField(min_value=0, max_value=MAX_COORDINATE)
    viewport_width = serializers.FloatField(min_value=100, max_value=MAX_COORDINATE)


class StartSerializer(serializers.Serializer[Any]):
    type = serializers.ChoiceField(choices=list(KINDS))
    region = RegionSerializer()


class OverlaySerializer(serializers.Serializer[Any]):
    open = serializers.BooleanField()


class CommandSerializer(serializers.Serializer[Any]):
    name = serializers.ChoiceField(choices=list(COMMANDS))
    arguments = serializers.DictField(child=serializers.JSONField(), required=False, default=dict)


_IDENTIFIER = r"^doc-[0-9a-f]{16}$"


class CloseSerializer(serializers.Serializer[Any]):
    discard = serializers.BooleanField()
    document_id = serializers.RegexField(_IDENTIFIER, required=False)


class OpenSerializer(serializers.Serializer[Any]):
    region = RegionSerializer()
    recent_id = serializers.IntegerField(required=False, min_value=1)


class OpenedSerializer(serializers.Serializer[Any]):
    opened = serializers.BooleanField()
    document_id = serializers.CharField(allow_blank=True)


class AutosaveItemSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    kind = serializers.CharField()
    title = serializers.CharField()
    saved_at = serializers.CharField()
    size = serializers.IntegerField()
    origin = serializers.CharField()
    source_name = serializers.CharField(allow_blank=True)


class RecoveryRestoreSerializer(serializers.Serializer[Any]):
    id = serializers.RegexField(r"^o[0-9]{1,10}-[0-9a-f]{8}\.doc-[0-9a-f]{16}$")
    region = RegionSerializer()


class RecoveryDiscardSerializer(serializers.Serializer[Any]):
    id = serializers.RegexField(r"^o[0-9]{1,10}-[0-9a-f]{8}\.doc-[0-9a-f]{16}$")
    confirm = serializers.BooleanField()


class ActivateSerializer(serializers.Serializer[Any]):
    document_id = serializers.RegexField(_IDENTIFIER)


class TabSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    kind = serializers.CharField()
    title = serializers.CharField()
    state = serializers.ChoiceField(choices=["starting", "ready", "failed", "none"])
    modified = serializers.BooleanField(allow_null=True)
    autosaved_at = serializers.CharField(allow_blank=True)


class _Empty(serializers.Serializer[Any]):
    pass


class SavedSerializer(serializers.Serializer[Any]):
    result = serializers.ChoiceField(choices=["saved", "cancelled"])


class StatusSerializer(serializers.Serializer[Any]):
    state = serializers.ChoiceField(choices=["none", "starting", "ready", "unresponsive", "failed"])
    reason = serializers.CharField(allow_blank=True)
    kind = serializers.CharField(allow_blank=True)
    title = serializers.CharField()
    modified = serializers.BooleanField(allow_null=True)
    timings = serializers.DictField(child=serializers.FloatField())
    request = serializers.ChoiceField(choices=["save", "save_as", "export_pdf", "close"], required=False)
    seconds = serializers.FloatField(required=False)
    active = serializers.CharField(allow_blank=True)
    documents = TabSerializer(many=True)


def _only_known(value: Any, serializer: serializers.Serializer[Any]) -> bool:
    return isinstance(value, dict) and not set(value) - set(serializer.fields)


def _data(serializer: type[serializers.Serializer[Any]], request: Request) -> dict[str, Any] | None:
    if not isinstance(request.data, dict):
        return None
    instance = serializer(data=request.data)
    if set(request.data) - set(instance.fields) or not instance.is_valid():
        return None
    # Nested objects are as strict as the top level: a key that is not part of the contract is a refusal.
    for name, field in instance.fields.items():
        nested = request.data.get(name)
        if isinstance(field, serializers.Serializer) and not _only_known(nested, field):
            return None
    return dict(instance.validated_data)


def _region(data: dict[str, Any]) -> Region | None:
    try:
        return Region(**{key: float(value) for key, value in data.items()})
    except (RegionError, TypeError, ValueError):
        return None


def _problem(request: Request, problem: EditorProblem) -> Any:
    return reason_response(request._request, problem.status, problem.code)


class _EditorView(GenericAPIView[Any]):
    def manager(self, request: Request) -> EmbeddedEditors | None:
        return current_manager()


class EditorStartView(_EditorView):
    serializer_class = StartSerializer

    def post(self, request: Request) -> Any:
        data = _data(StartSerializer, request)
        region = _region(data["region"]) if data else None
        if data is None or region is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "office")
        if refused is not None:
            return refused
        manager = self.manager(request)
        if manager is None:
            return error_response(request._request, 503)
        try:
            identifier = manager.start(data["type"], region)
        except EditorBusy:
            return reason_response(request._request, 409, "editor_busy")
        except EditorRefused as refusal:
            log_event(logger, "editor_refused", logging.WARNING, error_code=refusal.code)
            return reason_response(request._request, _refusal_status(refusal.code), refusal.code)
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({"document_id": identifier}, status=202)


def _refusal_status(code: str) -> int:
    """A refusal the person can act on (close a document) is a client error, not a server fault: it must not be
    logged as one. Anything else stays 'unavailable'."""
    return {"opening_disabled": 403, "not_enough_memory": 409}.get(code, 503)


class EditorWarmView(_EditorView):
    serializer_class = _Empty

    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        if editions.refusal(request, "office") is None:
            manager = self.manager(request)
            if manager is not None:
                manager.warm()
        return Response({}, status=202)


class EditorStatusView(_EditorView):
    serializer_class = StatusSerializer

    def get(self, request: Request) -> Any:
        manager = self.manager(request)
        if manager is None:
            return error_response(request._request, 503)
        return Response(manager.status())


class EditorRegionView(_EditorView):
    serializer_class = RegionSerializer

    def post(self, request: Request) -> Any:
        data = _data(RegionSerializer, request)
        region = _region(data) if data else None
        manager = self.manager(request)
        if region is None:
            return error_response(request._request, 400)
        if manager is None:
            return error_response(request._request, 503)
        manager.set_region(region)
        return Response({})


class EditorOverlayView(_EditorView):
    serializer_class = OverlaySerializer

    def post(self, request: Request) -> Any:
        data = _data(OverlaySerializer, request)
        manager = self.manager(request)
        if data is None:
            return error_response(request._request, 400)
        if manager is None:
            return error_response(request._request, 503)
        manager.set_overlay(bool(data["open"]))
        return Response({})


class EditorCommandView(_EditorView):
    serializer_class = CommandSerializer

    def post(self, request: Request) -> Any:
        data = _data(CommandSerializer, request)
        manager = self.manager(request)
        if data is None:
            return error_response(request._request, 400)
        if manager is None:
            return error_response(request._request, 503)
        try:
            manager.command(data["name"], data["arguments"])
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({})


class _DialogView(_EditorView):
    """Save and export ask where with the application's own dialog: one dialog at a time."""

    def run(self, request: Request, action: str) -> Any:
        manager = self.manager(request)
        if manager is None:
            return error_response(request._request, 503)
        picker: Picker | None = document_views.save_picker()
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            if action == "export":
                result = manager.export_pdf(picker)
            else:
                result = manager.save(picker, save_as=action == "save_as")
        except EditorProblem as problem:
            return _problem(request, problem)
        finally:
            document_views.dialog_lock.release()
        return Response({"result": result})


class EditorSaveView(_DialogView):
    serializer_class = _Empty

    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        return self.run(request, "save")


class EditorSaveAsView(_DialogView):
    serializer_class = _Empty

    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        return self.run(request, "save_as")


class EditorExportPdfView(_DialogView):
    serializer_class = _Empty

    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        return self.run(request, "export")


class EditorCloseView(_EditorView):
    serializer_class = CloseSerializer

    def post(self, request: Request) -> Any:
        data = _data(CloseSerializer, request)
        manager = self.manager(request)
        if data is None:
            return error_response(request._request, 400)
        if manager is None:
            return error_response(request._request, 503)
        try:
            manager.close(bool(data["discard"]), data.get("document_id"))
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({})


class EditorActivateView(_EditorView):
    """Shows another open document. The one shown so far is parked: nothing is closed, saved or discarded."""

    serializer_class = ActivateSerializer

    def post(self, request: Request) -> Any:
        data = _data(ActivateSerializer, request)
        manager = self.manager(request)
        if data is None:
            return error_response(request._request, 400)
        if manager is None:
            return error_response(request._request, 503)
        try:
            manager.activate(data["document_id"])
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({})


class EditorOpenView(_EditorView):
    """Opens an existing file in its own tab: chosen in the operating system dialog, or a Recent entry. The page never
    sends a path. Refused before any dialog is shown or any stored path is read while opening is off."""

    serializer_class = OpenedSerializer

    def post(self, request: Request) -> Any:
        data = _data(OpenSerializer, request)
        region = _region(data["region"]) if data else None
        if data is None or region is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "office")
        if refused is not None:
            return refused
        manager = self.manager(request)
        service = engine_views.current_service()
        if manager is None or service is None:
            return error_response(request._request, 503)
        if not service.opening_enabled:
            log_event(logger, "document_refused", logging.WARNING, error_code="opening_disabled")
            return reason_response(request._request, 403, "opening_disabled")
        chosen = None
        if "recent_id" in data:
            entry = recent_path(int(data["recent_id"]))
            if entry is None:
                return reason_response(request._request, 404, "unknown_document")
            chosen = entry
        else:
            picker = document_views.file_picker()
            if picker is None:
                return error_response(request._request, 503)
            if not document_views.dialog_lock.acquire(blocking=False):
                return error_response(request._request, 429)
            try:
                raw = picker()
            finally:
                document_views.dialog_lock.release()
            if raw is None:
                return Response({"opened": False, "document_id": ""})
            chosen = Path(raw)
        try:
            identifier = manager.open_file(chosen, region)
        except DocumentRefused as refusal:
            return rejection_response(request._request, refusal.reasons)
        except EditorBusy:
            return reason_response(request._request, 409, "editor_busy")
        except EditorRefused as refusal:
            log_event(logger, "editor_refused", logging.WARNING, error_code=refusal.code)
            return reason_response(request._request, _refusal_status(refusal.code), refusal.code)
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({"opened": True, "document_id": identifier}, status=202)


class EditorRecoveryListView(_EditorView):
    """Documents that had unsaved work when an earlier session ended (a crash, a forced end or an exit). Metadata
    only: no content is read or parsed to show them."""

    serializer_class = AutosaveItemSerializer

    def get(self, request: Request) -> Any:
        manager = self.manager(request)
        if manager is None:
            return error_response(request._request, 503)
        try:
            items = manager.recoverable()
        except OSError:
            return error_response(request._request, 503)
        return Response([describe(item) for item in items])


class EditorRecoveryRestoreView(_EditorView):
    """Opens one snapshot in a new tab as an untitled, unsaved document. It is never written back anywhere by itself."""

    serializer_class = OpenedSerializer

    def post(self, request: Request) -> Any:
        data = _data(RecoveryRestoreSerializer, request)
        region = _region(data["region"]) if data else None
        if data is None or region is None:
            return error_response(request._request, 400)
        manager = self.manager(request)
        if manager is None:
            return error_response(request._request, 503)
        try:
            identifier = manager.restore(str(data["id"]), region)
        except DocumentRefused as refusal:
            return rejection_response(request._request, refusal.reasons)
        except EditorRefused as refusal:
            log_event(logger, "editor_refused", logging.WARNING, error_code=refusal.code)
            return reason_response(request._request, _refusal_status(refusal.code), refusal.code)
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({"opened": True, "document_id": identifier}, status=202)


class EditorRecoveryDiscardView(_EditorView):
    """Removes one snapshot. Only after the person confirmed."""

    serializer_class = _Empty

    def post(self, request: Request) -> Any:
        data = _data(RecoveryDiscardSerializer, request)
        if data is None or data["confirm"] is not True:
            return error_response(request._request, 400)
        manager = self.manager(request)
        if manager is None:
            return error_response(request._request, 503)
        try:
            manager.discard_recovery(str(data["id"]))
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({})
