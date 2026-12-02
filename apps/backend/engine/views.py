"""Engine and document API. The client never sends or receives a path."""

import logging
from pathlib import Path
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views
from core.document_access import AccessError, validate_output_path
from core.errors import error_response, rejection_response
from core.logging_config import log_event
from engine.adapter import EXTENSIONS
from engine.service import CREATE_KIND, DocumentRejectedError, EngineService
from jobs import views as job_views
from jobs.manager import QueueFull
from jobs.recent import recent_files
from jobs.registry import JobFailed

logger = logging.getLogger("ioai.documents")

_service: EngineService | None = None


def set_service(service: EngineService | None) -> None:
    global _service
    _service = service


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


class RecentSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField()
    opened_at = serializers.DateTimeField()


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


class DocumentCreateView(GenericAPIView[Any]):
    """Asks where to save with the operating system dialog, then creates a blank document as a job."""

    serializer_class = CreateResultSerializer

    def post(self, request: Request) -> Any:
        data = _validated(CreateSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        manager = job_views.current_manager()
        saver = document_views.save_picker()
        if _service is None or _service.engine.state != "available" or manager is None or saver is None:
            return error_response(request._request, 503)
        suffix = EXTENSIONS[data["type"]]
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = saver(suffix)
            if chosen is None:
                return Response({"selected": False, "job_id": None})
            target = validate_output_path(chosen, suffix)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return error_response(request._request, 409 if error.code == "target_exists" else 400)
        finally:
            document_views.dialog_lock.release()
        try:
            job = manager.submit(CREATE_KIND, {"type": data["type"], "target": str(target)})
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"selected": True, "job_id": job.pk}, status=202)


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
                return Response({"opened": True, "name": _service.open_recent(data["recent_id"])})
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
            _service.open_in_editor(Path(chosen))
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
        return Response({"opened": True, "name": Path(chosen).name})


class RecentDocumentsView(GenericAPIView[Any]):
    """Recently opened documents on this computer: names and times only."""

    serializer_class = RecentSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response(
            [{"id": item.pk, "name": item.name, "opened_at": item.opened_at.isoformat()} for item in recent_files()]
        )
