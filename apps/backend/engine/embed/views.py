"""API of the document edited inside the application window (ADR 0009). The page sends rectangles and the names of
allowlisted commands; it never sends or receives a path, a window handle or a process id."""

from __future__ import annotations

import logging
import threading
from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.errors import error_response, reason_response
from core.logging_config import log_event
from engine import views as engine_views
from engine.embed import registry
from engine.embed.host import MAX_COORDINATE, Region, RegionError
from engine.embed.manager import (
    COMMANDS,
    EditorBusy,
    EditorProblem,
    EditorRefused,
    EmbeddedEditors,
    Picker,
)
from engine.embed.session import KINDS

logger = logging.getLogger("ioai.embed")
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


class CloseSerializer(serializers.Serializer[Any]):
    discard = serializers.BooleanField()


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

    @extend_schema(request=StartSerializer, responses={202: _Empty})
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
            manager.start(data["type"], region)
        except EditorBusy:
            return reason_response(request._request, 409, "editor_busy")
        except EditorRefused as refusal:
            log_event(logger, "editor_refused", logging.WARNING, error_code=refusal.code)
            return reason_response(request._request, 503, refusal.code)
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({}, status=202)


class EditorWarmView(_EditorView):
    serializer_class = _Empty

    @extend_schema(request=_Empty, responses={202: _Empty})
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

    @extend_schema(request=RegionSerializer, responses={200: _Empty})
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

    @extend_schema(request=OverlaySerializer, responses={200: _Empty})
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

    @extend_schema(request=CommandSerializer, responses={200: _Empty})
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

    @extend_schema(request=_Empty, responses={200: SavedSerializer})
    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        return self.run(request, "save")


class EditorSaveAsView(_DialogView):
    serializer_class = _Empty

    @extend_schema(request=_Empty, responses={200: SavedSerializer})
    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        return self.run(request, "save_as")


class EditorExportPdfView(_DialogView):
    serializer_class = _Empty

    @extend_schema(request=_Empty, responses={200: SavedSerializer})
    def post(self, request: Request) -> Any:
        if _data(_Empty, request) is None:
            return error_response(request._request, 400)
        return self.run(request, "export")


class EditorCloseView(_EditorView):
    serializer_class = CloseSerializer

    @extend_schema(request=CloseSerializer, responses={200: _Empty})
    def post(self, request: Request) -> Any:
        data = _data(CloseSerializer, request)
        manager = self.manager(request)
        if data is None:
            return error_response(request._request, 400)
        if manager is None:
            return error_response(request._request, 503)
        try:
            manager.close(bool(data["discard"]))
        except EditorProblem as problem:
            return _problem(request, problem)
        return Response({})
