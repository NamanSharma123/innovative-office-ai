"""PDF API. Files come only from the operating system's dialogs; the client holds opaque IDs, never paths."""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.http import HttpResponseBase
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.document_access import GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from core.logging_config import log_event
from engine.pdf import (
    BATCH,
    IMAGE_SUFFIXES,
    MAX_INPUTS,
    MAX_PAGES,
    MAX_QUERY,
    OUTPUT_SUFFIXES,
    PASSWORD_OPERATIONS,
    PREVIEW_MAX_SIDE,
    PREVIEW_MIN_SIDE,
    output_suffix,
)
from engine.pdf_marks import MAX_MARK_TEXT, MAX_NOTE_TEXT, MAX_PASSWORD_BYTES, MIN_PASSWORD
from engine.pdf_service import PdfService
from jobs import views as job_views
from jobs.manager import QueueFull
from jobs.registry import JobFailed

logger = logging.getLogger("ioai.pdf")

_service: PdfService | None = None
# Shows the system's print window for a PDF this application made. Set by the desktop shell.
print_pdf: Callable[[bytes], bool] | None = None


def set_pdf_service(service: PdfService | None) -> None:
    global _service
    _service = service


def current_pdf_service() -> PdfService | None:
    return _service


class PdfStateSerializer(serializers.Serializer[Any]):
    enabled = serializers.BooleanField()
    test_only = serializers.BooleanField()


class PdfPickSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=["pdf", "image"])


class PdfLookSerializer(serializers.Serializer[Any]):
    document = serializers.CharField(max_length=64)
    page = serializers.IntegerField(min_value=1, max_value=MAX_PAGES, required=False)
    side = serializers.IntegerField(min_value=PREVIEW_MIN_SIDE, max_value=PREVIEW_MAX_SIDE, required=False)
    query = serializers.CharField(max_length=MAX_QUERY, required=False, allow_blank=False)


class PdfLookResultSerializer(serializers.Serializer[Any]):
    pages = serializers.IntegerField()
    page = serializers.IntegerField(required=False)
    bytes = serializers.IntegerField(required=False)
    metadata = serializers.DictField(child=serializers.CharField(), required=False)
    png = serializers.CharField(required=False)
    matches = serializers.ListField(child=serializers.DictField(child=serializers.IntegerField()), required=False)
    total = serializers.IntegerField(required=False)


class PdfResultSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField(max_length=64)


class PdfRunSerializer(serializers.Serializer[Any]):
    operation = serializers.ChoiceField(choices=sorted(OUTPUT_SUFFIXES))
    documents = serializers.ListField(child=serializers.CharField(max_length=64), min_length=1, max_length=MAX_INPUTS)
    pages = serializers.RegexField(r"^[0-9, -]{0,500}$", required=False, allow_blank=True)
    angle = serializers.ChoiceField(choices=[90, 180, 270], required=False)
    every = serializers.IntegerField(min_value=1, max_value=MAX_PAGES, required=False)
    quality = serializers.IntegerField(min_value=30, max_value=90, required=False)
    page = serializers.IntegerField(min_value=1, max_value=MAX_PAGES, required=False)
    start = serializers.IntegerField(min_value=1, max_value=99_999, required=False)
    text = serializers.CharField(max_length=MAX_NOTE_TEXT, required=False)
    password = serializers.CharField(max_length=MAX_PASSWORD_BYTES, required=False, trim_whitespace=False)


class PdfPrintSerializer(serializers.Serializer[Any]):
    document = serializers.CharField(max_length=64)


class PdfPrintResultSerializer(serializers.Serializer[Any]):
    printing = serializers.BooleanField()


def private_values(data: dict[str, Any]) -> dict[str, str] | None:
    """The typed words or password one operation needs. None if one is missing, wrong or not wanted here."""
    operation = data["operation"]
    limits = {"watermark": MAX_MARK_TEXT, "highlight": MAX_QUERY, "note": MAX_NOTE_TEXT}
    if ("text" in data) != (operation in limits) or ("password" in data) != (operation in PASSWORD_OPERATIONS):
        return None
    if "text" in data:
        return {"text": data["text"]} if len(data["text"]) <= limits[operation] else None
    if "password" in data:
        password = data["password"]
        short = operation == "protect" and len(password) < MIN_PASSWORD
        return None if short or len(password.encode()) > MAX_PASSWORD_BYTES else {"password": password}
    return {}


class PdfRunResultSerializer(serializers.Serializer[Any]):
    selected = serializers.BooleanField()
    job_id = serializers.CharField(allow_null=True)


def validated(serializer: type[serializers.Serializer[Any]], request: Request) -> dict[str, Any] | None:
    if not isinstance(request.data, dict):
        return None
    instance = serializer(data=request.data)
    if set(request.data) - set(instance.fields) or not instance.is_valid():
        return None
    return dict(instance.validated_data)


def _ready(request: Request) -> PdfService | HttpResponseBase:
    """The service if PDF tools may take user files, otherwise the refusal. Checked before any dialog."""
    if _service is None:
        return error_response(request._request, 503)
    if not _service.enabled:
        return reason_response(request._request, 403, "pdf_disabled")
    return _service


def resolve_document(request: Request, document_id: str, suffixes: tuple[str, ...]) -> Path | HttpResponseBase:
    try:
        path = GRANTS.resolve(document_id)
    except AccessError as error:
        return reason_response(request._request, 404 if error.code == "unknown_document" else 400, error.code)
    if path.suffix.lower() not in suffixes:
        return reason_response(request._request, 400, "unsupported_type")
    return path


class PdfStateView(GenericAPIView[Any]):
    """Whether this build accepts PDF and image files chosen by the user."""

    serializer_class = PdfStateSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response({"enabled": _service.enabled, "test_only": _service.test_only})


class PdfPickView(GenericAPIView[Any]):
    """Shows the file dialog for one PDF or picture."""

    serializer_class = document_views.PickResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(PdfPickSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        ready = _ready(request)
        if not isinstance(ready, PdfService):
            return ready
        picker = document_views.file_picker() if data["kind"] == "pdf" else document_views.image_picker()
        if picker is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        suffixes = (".pdf",) if data["kind"] == "pdf" else IMAGE_SUFFIXES
        try:
            chosen = picker()
            if chosen is None:
                return Response({"selected": False, "document": None})
            grant = GRANTS.grant(chosen, suffixes)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 400, error.code)
        finally:
            document_views.dialog_lock.release()
        return Response({"selected": True, "document": {"id": grant.document_id, "name": grant.name}})


class PdfLookView(GenericAPIView[Any]):
    """Page count and properties of a picked PDF, or a picture of one page."""

    serializer_class = PdfLookResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(PdfLookSerializer, request)
        if data is None or ("query" in data and ("page" in data or "side" in data)):
            return error_response(request._request, 400)
        service = _ready(request)
        if not isinstance(service, PdfService):
            return service
        path = resolve_document(request, data["document"], (".pdf",))
        if not isinstance(path, Path):
            return path
        try:
            return Response(service.look(path, data.get("page"), data.get("side"), data.get("query")))
        except JobFailed as failure:
            return reason_response(request._request, 422, failure.code)


class PdfRunView(GenericAPIView[Any]):
    """Asks where to save with the operating system dialog, then runs one operation as a job."""

    serializer_class = PdfRunResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(PdfRunSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        basic = data["operation"] in editions.PDF_BASIC_OPERATIONS
        refused = editions.refusal(request, "pdf_basic" if basic else "pdf_advanced")
        if refused is not None:
            return refused
        service = _ready(request)
        if not isinstance(service, PdfService):
            return service
        operation, documents = data["operation"], data["documents"]
        many = operation in ("merge", "from_images") or operation in BATCH
        private = private_values(data)
        missing = (
            (operation == "merge" and len(documents) < 2) or (not many and len(documents) != 1)
            or (operation in ("pages", "delete") and not data.get("pages"))
            or (operation == "note" and "page" not in data) or private is None
            or (operation == "rotate" and "angle" not in data)
        )
        if missing:
            return error_response(request._request, 400)
        suffixes = IMAGE_SUFFIXES if operation == "from_images" else (".pdf",)
        inputs: list[Path] = []
        for document_id in documents:
            path = resolve_document(request, document_id, suffixes)
            if not isinstance(path, Path):
                return path
            inputs.append(path)
        saver, manager = document_views.save_picker(), job_views.current_manager()
        if saver is None or manager is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        suffix = output_suffix(operation, len(inputs))
        try:
            chosen = saver(suffix)
            if chosen is None:
                return Response({"selected": False, "job_id": None})
            target = validate_output_path(chosen, suffix, (suffix,))
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 409 if error.code == "target_exists" else 400, error.code)
        finally:
            document_views.dialog_lock.release()
        names = ("pages", "angle", "every", "quality", "page", "start")
        options: dict[str, Any] = {key: data[key] for key in names if key in data}
        try:
            job = service.submit(manager, operation, inputs, target, options, private)
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"selected": True, "job_id": job.pk}, status=202)


class PdfPrintView(GenericAPIView[Any]):
    """Opens the system's print window for a chosen PDF. Only pictures of its pages leave the protected reader."""

    serializer_class = PdfPrintResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(PdfPrintSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "pdf_basic")
        if refused is not None:
            return refused
        service = _ready(request)
        if not isinstance(service, PdfService):
            return service
        path = resolve_document(request, data["document"], (".pdf",))
        if not isinstance(path, Path):
            return path
        show = print_pdf
        if show is None:
            return error_response(request._request, 503)
        try:
            payload = service.printable(path)
        except JobFailed as failure:
            return reason_response(request._request, 422, failure.code)
        if not payload.startswith(b"%PDF-") or not show(payload):
            return error_response(request._request, 429)
        return Response({"printing": True})


class PdfOpenResultView(GenericAPIView[Any]):
    """Lets the page show a PDF that a finished job saved, without asking the person to pick it again."""

    serializer_class = document_views.PickResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(PdfResultSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        service = _ready(request)
        if not isinstance(service, PdfService):
            return service
        saved = service.saved_file(data["job_id"])
        if saved is None:
            return error_response(request._request, 404)
        if saved.suffix.lower() != ".pdf":
            return reason_response(request._request, 400, "unsupported_type")
        try:
            grant = GRANTS.grant(str(saved), (".pdf",))
        except AccessError as error:
            return reason_response(request._request, 404 if error.code == "unknown_document" else 400, error.code)
        return Response({"selected": True, "document": {"id": grant.document_id, "name": grant.name}})
