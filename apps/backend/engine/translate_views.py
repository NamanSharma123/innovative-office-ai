"""Translation API. Text arrives in the authenticated request and is held in memory only."""

import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from engine import mac_documents
from engine.pdf_views import validated
from engine.text_documents import WRITERS, clean, write_formatted_docx
from engine.translate import DOCUMENT_SUFFIXES, MAX_DOCUMENT_TEXT, MAX_TEXT, MODELS
from engine.translate_service import TranslateService
from jobs import views as job_views
from jobs.manager import QueueFull

_service: TranslateService | None = None


def set_translate_service(service: TranslateService | None) -> None:
    global _service
    _service = service


class TranslateStateSerializer(serializers.Serializer[Any]):
    directions = serializers.ListField(child=serializers.CharField())
    max_characters = serializers.IntegerField()
    documents = serializers.BooleanField()
    pdf = serializers.BooleanField()


class TranslateRunSerializer(serializers.Serializer[Any]):
    direction = serializers.ChoiceField(choices=list(MODELS))
    text = serializers.CharField(max_length=MAX_TEXT, trim_whitespace=False)


class TranslateRunResultSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField()


class TranslateTextSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(allow_blank=True)
    numbers_differ = serializers.BooleanField()
    source = serializers.CharField(required=False)  # type: ignore[assignment]


class TranslateStateView(GenericAPIView[Any]):
    """The directions whose model files are installed and exactly as published."""

    serializer_class = TranslateStateSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response({"directions": _service.directions(), "max_characters": MAX_TEXT,
                         "documents": _service.documents, "pdf": mac_documents.available()})


class TranslateRunView(GenericAPIView[Any]):
    """Starts a translation as a job."""

    serializer_class = TranslateRunResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(TranslateRunSerializer, request)
        if data is None or not data["text"].strip():
            return error_response(request._request, 400)
        refused = editions.refusal(request, "translation")
        if refused is not None:
            return refused
        manager = job_views.current_manager()
        if _service is None or manager is None:
            return error_response(request._request, 503)
        if data["direction"] not in _service.directions():
            return reason_response(request._request, 409, "translation_unavailable")
        try:
            job = _service.submit(manager, data["direction"], data["text"])
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"job_id": job.pk}, status=202)


class TranslateTextView(GenericAPIView[Any]):
    """The translation a finished job made. Gone after a restart."""

    serializer_class = TranslateTextSerializer

    def get(self, request: Request, job_id: str) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        result = _service.result(job_id)
        if result is None:
            return reason_response(request._request, 404, "result_gone")
        return Response({key: value for key, value in result.items() if key != "formats"})


class TranslateDocumentSerializer(serializers.Serializer[Any]):
    direction = serializers.ChoiceField(choices=list(MODELS))


class TranslateDocumentResultSerializer(serializers.Serializer[Any]):
    selected = serializers.BooleanField()
    job_id = serializers.CharField(allow_null=True)
    name = serializers.CharField(allow_null=True)


class TranslateDocumentView(GenericAPIView[Any]):
    """Asks which TXT or DOCX, then translates its text as a job. The file is only read, inside the worker boundary."""

    serializer_class = TranslateDocumentResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(TranslateDocumentSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "translation")
        if refused is not None:
            return refused
        manager, picker = job_views.current_manager(), document_views.translation_picker()
        if _service is None or manager is None or picker is None or not _service.documents:
            return error_response(request._request, 503)
        if data["direction"] not in _service.directions():
            return reason_response(request._request, 409, "translation_unavailable")
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
            if chosen is None:
                return Response({"selected": False, "job_id": None, "name": None})
            grant = GRANTS.grant(chosen, DOCUMENT_SUFFIXES)
            job = _service.submit(manager, data["direction"], GRANTS.resolve(grant.document_id))
        except AccessError as error:
            logging.getLogger("ioai.translate").warning("document_refused")
            return reason_response(request._request, 400, error.code)
        except QueueFull:
            return error_response(request._request, 429)
        finally:
            document_views.dialog_lock.release()
        return Response({"selected": True, "job_id": job.pk, "name": grant.name}, status=202)


class TranslateSaveSerializer(serializers.Serializer[Any]):
    format = serializers.ChoiceField(choices=["txt", "docx", "pdf"])
    text = serializers.CharField(max_length=MAX_DOCUMENT_TEXT * 4, trim_whitespace=False)
    # The document translation this text came from. Its paragraph formats are used if the paragraphs still match.
    job_id = serializers.RegexField(r"^[0-9a-f]{32}$", required=False)


def _write(data: dict[str, Any], target: Path) -> None:
    made = _service.result(data["job_id"]) if _service is not None and "job_id" in data else None
    formats = made.get("formats") if made else None
    text = clean(data["text"])
    if data["format"] == "txt":
        WRITERS["txt"](text, target)
        return
    if formats is None or len(formats) != text.count("\n") + 1:
        formats = ["||"] * (text.count("\n") + 1)
    if data["format"] == "docx":
        write_formatted_docx(text, formats, target)
        return
    # The PDF is made from the document written here, by the bundled engine in its sandbox. No picked file reaches it.
    with tempfile.TemporaryDirectory(prefix="translate-pdf-") as folder:
        source = Path(folder) / "input.docx"
        write_formatted_docx(text, formats, source)
        target.write_bytes(mac_documents.docx_pdf(source.read_bytes()))


class TranslateSaveView(GenericAPIView[Any]):
    """Saves the (possibly edited) translation where the person chooses. An existing file is never replaced."""

    serializer_class = TranslateSaveSerializer

    def post(self, request: Request) -> Any:
        data = validated(TranslateSaveSerializer, request)
        if data is None or not data["text"].strip():
            return error_response(request._request, 400)
        saver = document_views.save_picker()
        if saver is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        if data["format"] == "pdf" and not mac_documents.available():
            document_views.dialog_lock.release()
            return reason_response(request._request, 409, "pdf_unavailable")
        suffix = f".{data['format']}"
        try:
            chosen = saver(suffix)
            if chosen is None:
                return Response({"saved": False, "name": None})
            target = validate_output_path(chosen, suffix, (suffix,))
            with atomic_output(target) as temporary:
                _write(data, temporary)
        except AccessError as error:
            logging.getLogger("ioai.translate").warning("document_refused")
            return reason_response(request._request, 409 if error.code == "target_exists" else 400, error.code)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except (OSError, ValueError, subprocess.SubprocessError):
            return reason_response(request._request, 500, "save_failed")
        finally:
            document_views.dialog_lock.release()
        return Response({"saved": True, "name": target.name})
