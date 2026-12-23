"""Translation API. Text arrives in the authenticated request and is held in memory only."""

import logging
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import AccessError, validate_output_path
from core.errors import error_response, reason_response
from engine.pdf_views import validated
from engine.text_documents import WRITERS
from engine.translate import MAX_TEXT, MODELS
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


class TranslateRunSerializer(serializers.Serializer[Any]):
    direction = serializers.ChoiceField(choices=list(MODELS))
    text = serializers.CharField(max_length=MAX_TEXT, trim_whitespace=False)


class TranslateRunResultSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField()


class TranslateTextSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(allow_blank=True)
    numbers_differ = serializers.BooleanField()


class TranslateStateView(GenericAPIView[Any]):
    """The directions whose model files are installed and exactly as published."""

    serializer_class = TranslateStateSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response({"directions": _service.directions(), "max_characters": MAX_TEXT})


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
        return Response(result)


class TranslateSaveSerializer(serializers.Serializer[Any]):
    format = serializers.ChoiceField(choices=["txt", "docx"])
    text = serializers.CharField(max_length=MAX_TEXT * 4, trim_whitespace=False)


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
        suffix = f".{data['format']}"
        try:
            chosen = saver(suffix)
            if chosen is None:
                return Response({"saved": False, "name": None})
            target = validate_output_path(chosen, suffix, (suffix,))
            with atomic_output(target) as temporary:
                WRITERS[data["format"]](data["text"], temporary)
        except AccessError as error:
            logging.getLogger("ioai.translate").warning("document_refused")
            return reason_response(request._request, 409 if error.code == "target_exists" else 400, error.code)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        finally:
            document_views.dialog_lock.release()
        return Response({"saved": True, "name": target.name})
