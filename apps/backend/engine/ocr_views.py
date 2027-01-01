"""OCR API. Pictures and PDF files come only from the operating system's dialogs; the client holds opaque IDs."""

import logging
from pathlib import Path
from typing import Any

from django.http import HttpResponseBase
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from core.logging_config import log_event
from engine.ocr import CHOICES, MAX_PDF_PAGES, MAX_TEXT
from engine.ocr_service import OcrService
from engine.pdf import IMAGE_SUFFIXES
from engine.pdf_views import resolve_document, validated
from engine.text_documents import WRITERS
from jobs import views as job_views
from jobs.manager import QueueFull
from jobs.registry import JobFailed

logger = logging.getLogger("ioai.ocr")

SOURCE_SUFFIXES = (*IMAGE_SUFFIXES, ".pdf")
_service: OcrService | None = None


def set_ocr_service(service: OcrService | None) -> None:
    global _service
    _service = service


def current_ocr_service() -> OcrService | None:
    return _service


class OcrStateSerializer(serializers.Serializer[Any]):
    enabled = serializers.BooleanField()
    test_only = serializers.BooleanField()
    languages = serializers.ListField(child=serializers.CharField())


class OcrPickSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=["image", "pdf"])


class OcrLookSerializer(serializers.Serializer[Any]):
    document = serializers.CharField(max_length=64)
    page = serializers.IntegerField(min_value=1, max_value=MAX_PDF_PAGES, default=1)


class OcrLookResultSerializer(serializers.Serializer[Any]):
    pages = serializers.IntegerField()
    page = serializers.IntegerField()
    png = serializers.CharField()


class OcrRegionSerializer(serializers.Serializer[Any]):
    """A part of the page, as fractions of its width and height."""

    left = serializers.FloatField(min_value=0, max_value=1)
    top = serializers.FloatField(min_value=0, max_value=1)
    width = serializers.FloatField(min_value=0.01, max_value=1)
    height = serializers.FloatField(min_value=0.01, max_value=1)

    def validate(self, attrs: dict[str, float]) -> dict[str, float]:
        # NaN fails these comparisons, so it is refused as well.
        if not (attrs["left"] + attrs["width"] <= 1.0001 and attrs["top"] + attrs["height"] <= 1.0001):
            raise serializers.ValidationError("invalid_region")
        return attrs


class OcrRunSerializer(serializers.Serializer[Any]):
    document = serializers.CharField(max_length=64)
    language = serializers.ChoiceField(choices=list(CHOICES))
    columns = serializers.BooleanField(default=False)
    pages = serializers.RegexField(r"^[0-9, -]{0,500}$", required=False, allow_blank=True)
    region = OcrRegionSerializer(required=False)
    searchable = serializers.BooleanField(default=False)


class OcrRunResultSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField(allow_null=True)


class OcrTextSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(allow_blank=True)
    truncated = serializers.BooleanField()
    pages = serializers.IntegerField()
    confidence = serializers.IntegerField(allow_null=True)
    doubtful = serializers.ListField(child=serializers.CharField())


class OcrSaveSerializer(serializers.Serializer[Any]):
    format = serializers.ChoiceField(choices=sorted(WRITERS))
    text = serializers.CharField(max_length=MAX_TEXT, trim_whitespace=False)


class OcrSaveResultSerializer(serializers.Serializer[Any]):
    saved = serializers.BooleanField()
    name = serializers.CharField(allow_null=True)


def _ready(request: Request) -> OcrService | HttpResponseBase:
    if _service is None:
        return error_response(request._request, 503)
    if not _service.enabled:
        return reason_response(request._request, 403, "ocr_disabled")
    return _service


class OcrStateView(GenericAPIView[Any]):
    """Whether this build accepts pictures chosen by the user, and which languages can be read."""

    serializer_class = OcrStateSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response({
            "enabled": _service.enabled, "test_only": _service.test_only, "languages": _service.languages(),
        })


class OcrPickView(GenericAPIView[Any]):
    """Shows the file dialog for one picture or scanned PDF."""

    serializer_class = document_views.PickResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(OcrPickSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        ready = _ready(request)
        if not isinstance(ready, OcrService):
            return ready
        picker = document_views.file_picker() if data["kind"] == "pdf" else document_views.image_picker()
        if picker is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
            if chosen is None:
                return Response({"selected": False, "document": None})
            grant = GRANTS.grant(chosen, (".pdf",) if data["kind"] == "pdf" else IMAGE_SUFFIXES)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 400, error.code)
        finally:
            document_views.dialog_lock.release()
        return Response({"selected": True, "document": {"id": grant.document_id, "name": grant.name}})


class OcrLookView(GenericAPIView[Any]):
    """A small picture of the chosen file, or of one page of it."""

    serializer_class = OcrLookResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(OcrLookSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        service = _ready(request)
        if not isinstance(service, OcrService):
            return service
        path = resolve_document(request, data["document"], SOURCE_SUFFIXES)
        if not isinstance(path, Path):
            return path
        try:
            return Response(service.look(path, data["page"]))
        except JobFailed as failure:
            return reason_response(request._request, 422, failure.code)


class OcrRunView(GenericAPIView[Any]):
    """Starts recognition as a job."""

    serializer_class = OcrRunResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(OcrRunSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "ocr_basic")
        if refused is not None:
            return refused
        service = _ready(request)
        if not isinstance(service, OcrService):
            return service
        if data["language"] not in service.languages():
            return reason_response(request._request, 409, "language_unavailable")
        path = resolve_document(request, data["document"], SOURCE_SUFFIXES)
        if not isinstance(path, Path):
            return path
        # Whole PDF documents are part of the advanced recognition tools.
        advanced = path.suffix.lower() == ".pdf" or data["searchable"]
        refused = editions.refusal(request, "ocr_advanced") if advanced else None
        if refused is not None:
            return refused
        manager = job_views.current_manager()
        if manager is None:
            return error_response(request._request, 503)
        target: Path | None = None
        if data["searchable"]:
            saver = document_views.save_picker()
            if saver is None:
                return error_response(request._request, 503)
            if not document_views.dialog_lock.acquire(blocking=False):
                return error_response(request._request, 429)
            try:
                chosen = saver(".pdf")
                if chosen is None:
                    return Response({"job_id": None})
                target = validate_output_path(chosen, ".pdf", (".pdf",))
            except AccessError as error:
                log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
                return reason_response(request._request, 409 if error.code == "target_exists" else 400, error.code)
            finally:
                document_views.dialog_lock.release()
        try:
            job = service.submit(
                manager, path, data["language"], data.get("columns", False), data.get("pages", ""),
                dict(data["region"]) if "region" in data else None, target,
            )
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"job_id": job.pk}, status=202)


class OcrTextView(GenericAPIView[Any]):
    """The text a finished job read. It is held in memory only, so it is gone after a restart."""

    serializer_class = OcrTextSerializer

    def get(self, request: Request, job_id: str) -> Any:
        service = _ready(request)
        if not isinstance(service, OcrService):
            return service
        result = service.result(job_id)
        if result is None:
            return reason_response(request._request, 404, "result_gone")
        return Response({key: result[key] for key in ("text", "truncated", "pages", "confidence", "doubtful")})


class OcrSaveView(GenericAPIView[Any]):
    """Saves the (possibly edited) text where the user chooses. An existing file is never replaced."""

    serializer_class = OcrSaveResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(OcrSaveSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "ocr_basic" if data["format"] == "txt" else "ocr_advanced")
        if refused is not None:
            return refused
        service = _ready(request)
        if not isinstance(service, OcrService):
            return service
        saver = document_views.save_picker()
        if saver is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        suffix = f".{data['format']}"
        try:
            chosen = saver(suffix)
            if chosen is None:
                return Response({"saved": False, "name": None})
            target = validate_output_path(chosen, suffix, (suffix,))
            with atomic_output(target) as temporary:
                WRITERS[data["format"]](data["text"], temporary)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 409 if error.code == "target_exists" else 400, error.code)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        finally:
            document_views.dialog_lock.release()
        return Response({"saved": True, "name": target.name})
