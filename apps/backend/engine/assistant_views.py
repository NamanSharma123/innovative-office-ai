"""Writing assistant API. Typed text arrives in the authenticated request; files come only from the system dialog."""

import logging
import sys
from pathlib import Path
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from core.logging_config import log_event
from engine import assistant, assistant_models, assistant_modes, extract
from engine.assistant_export import write_docx
from engine.assistant_service import AssistantService
from engine.pdf_views import validated
from engine.text_documents import write_txt
from jobs import views as job_views
from jobs.manager import QueueFull
from jobs.registry import JobFailed

logger = logging.getLogger("ioai.assistant")

_service: AssistantService | None = None


def set_assistant_service(service: AssistantService | None) -> None:
    global _service
    _service = service


_HEX = r"^[0-9a-f]{32}$"


class ModelStatusSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    name = serializers.CharField()
    short_name = serializers.CharField()
    licence = serializers.CharField()
    status = serializers.ChoiceField(choices=["ready", "missing", "changed"])
    tasks = serializers.ListField(child=serializers.CharField())
    limits = serializers.CharField()
    need_bytes = serializers.IntegerField()
    manifest = serializers.ChoiceField(choices=["verified", "unsigned", "untrusted", "invalid"])


class AssistantStateSerializer(serializers.Serializer[Any]):
    problem = serializers.CharField(allow_null=True)
    model = serializers.CharField()
    model_licence = serializers.CharField()
    runtime = serializers.CharField()
    available_memory_bytes = serializers.IntegerField()
    total_memory_bytes = serializers.IntegerField()
    recommended_memory_bytes = serializers.IntegerField()
    threads = serializers.IntegerField()
    busy = serializers.BooleanField()
    max_characters = serializers.IntegerField()
    mode = serializers.CharField(allow_null=True)
    models = ModelStatusSerializer(many=True)


class AssistantRunSerializer(serializers.Serializer[Any]):
    task = serializers.ChoiceField(choices=list(assistant.TASKS))
    language = serializers.ChoiceField(choices=list(assistant.LANGUAGES))
    text = serializers.CharField(max_length=assistant.MAX_INSTRUCTION, trim_whitespace=False)
    conversation = serializers.RegexField(_HEX, required=False)
    attachment = serializers.RegexField(_HEX, required=False)
    regenerate = serializers.BooleanField(required=False)
    mode = serializers.ChoiceField(choices=list(assistant_modes.REQUESTABLE), required=False)
    model = serializers.ChoiceField(choices=list(assistant_models.REQUESTABLE), required=False)


class AssistantRunResultSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField()
    conversation = serializers.CharField()


class AssistantOutputSerializer(serializers.Serializer[Any]):
    state = serializers.ChoiceField(choices=["loading", "writing", "done", "stopped", "failed"])
    text = serializers.CharField(allow_blank=True)
    conversation = serializers.CharField()
    document_shortened = serializers.BooleanField()
    first_text_ms = serializers.IntegerField(allow_null=True)
    total_ms = serializers.IntegerField(allow_null=True)
    saved = serializers.BooleanField()
    mode = serializers.CharField()
    model = serializers.CharField()
    model_name = serializers.CharField()
    routing = serializers.CharField()
    substituted = serializers.BooleanField()


class AttachmentSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    name = serializers.CharField()
    characters = serializers.IntegerField()
    truncated = serializers.BooleanField()


class AttachResultSerializer(serializers.Serializer[Any]):
    selected = serializers.BooleanField()
    attachment = AttachmentSerializer(allow_null=True)


class ConversationSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    title = serializers.CharField(allow_blank=True)
    updated = serializers.FloatField()


class TurnSerializer(serializers.Serializer[Any]):
    task = serializers.CharField()
    language = serializers.CharField()
    user = serializers.CharField(allow_blank=True)
    assistant = serializers.CharField(allow_blank=True)
    attachment = serializers.CharField(allow_blank=True)
    stopped = serializers.BooleanField()


class ConversationDetailSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    turns = TurnSerializer(many=True)


class ConversationDeleteSerializer(serializers.Serializer[Any]):
    conversation = serializers.RegexField(_HEX, required=False)


class RemovedSerializer(serializers.Serializer[Any]):
    removed = serializers.IntegerField()


class ExportSerializer(serializers.Serializer[Any]):
    format = serializers.ChoiceField(choices=["docx", "txt"])
    text = serializers.CharField(max_length=40_000, trim_whitespace=False)


class ExportResultSerializer(serializers.Serializer[Any]):
    saved = serializers.BooleanField()
    name = serializers.CharField(allow_null=True)


class AssistantStateView(GenericAPIView[Any]):
    """Whether the assistant can answer on this computer, and what it needs."""

    serializer_class = AssistantStateSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response(_service.state())


class AssistantRunView(GenericAPIView[Any]):
    """Starts one answer as a job."""

    serializer_class = AssistantRunResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(AssistantRunSerializer, request)
        if data is None or not data["text"].strip():
            return error_response(request._request, 400)
        refused = editions.refusal(request, "ai")
        if refused is not None:
            return refused
        manager = job_views.current_manager()
        if _service is None or manager is None:
            return error_response(request._request, 503)
        problem = _service.problem()
        if problem is not None:
            return reason_response(request._request, 409, problem)
        if data["task"] == "ask" and not data.get("attachment"):
            return reason_response(request._request, 400, "attachment_needed")
        if data.get("attachment") and _service.attachment(data["attachment"]) is None:
            return reason_response(request._request, 404, "attachment_gone")
        asked = data.get("model", "auto")
        if asked != "auto" and data["task"] not in assistant_models.SPECS[asked].tasks:
            return reason_response(request._request, 409, "model_task_unsupported")
        try:
            job, conversation = _service.submit(manager, data)
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"job_id": job.pk, "conversation": conversation}, status=202)


class AssistantOutputView(GenericAPIView[Any]):
    """What the answer holds so far. Gone after a restart; saved conversations keep it."""

    serializer_class = AssistantOutputSerializer

    def get(self, request: Request, job_id: str) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        found = _service.output(job_id)
        if found is None:
            return reason_response(request._request, 404, "result_gone")
        return Response(found)


class AssistantAttachView(GenericAPIView[Any]):
    """Shows the file dialog and reads the text of the chosen document inside the parser container."""

    serializer_class = AttachResultSerializer

    def post(self, request: Request) -> Any:
        if request.data not in ({}, None):
            return error_response(request._request, 400)
        refused = editions.refusal(request, "ai")
        if refused is not None:
            return refused
        picker = document_views.text_picker()
        if _service is None or picker is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
            if chosen is None:
                return Response({"selected": False, "attachment": None})
            allowed = (".txt",) if sys.platform == "darwin" else extract.SUFFIXES
            path = GRANTS.resolve(GRANTS.grant(chosen, allowed).document_id)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 400, error.code)
        finally:
            document_views.dialog_lock.release()
        try:
            return Response({"selected": True, "attachment": _service.attach(path)})
        except JobFailed as failure:
            return reason_response(request._request, 422, failure.code)


class ConversationListView(ListAPIView[Any]):
    """Saved conversations, newest first."""

    serializer_class = ConversationSerializer

    def get(self, request: Request) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        return Response(_service.history.listed())


class ConversationDetailView(GenericAPIView[Any]):
    serializer_class = ConversationDetailSerializer

    def get(self, request: Request, conversation: str) -> Any:
        if _service is None:
            return error_response(request._request, 503)
        found = _service.history.read(conversation)
        if found is None:
            return error_response(request._request, 404)
        return Response(ConversationDetailSerializer({"id": conversation, "turns": found["turns"]}).data)


class ConversationDeleteView(GenericAPIView[Any]):
    """Deletes one saved conversation, or all of them when none is named."""

    serializer_class = RemovedSerializer

    def post(self, request: Request) -> Any:
        data = validated(ConversationDeleteSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        if _service is None:
            return error_response(request._request, 503)
        if "conversation" in data:
            return Response({"removed": int(_service.history.delete(data["conversation"]))})
        return Response({"removed": _service.history.clear()})


class AssistantExportView(GenericAPIView[Any]):
    """Saves an answer to a new file the person names. Nothing existing is ever replaced."""

    serializer_class = ExportResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(ExportSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        saver = document_views.save_picker()
        if saver is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        suffix = "." + data["format"]
        try:
            chosen = saver(suffix)
            if chosen is None:
                return Response({"saved": False, "name": None})
            target: Path = validate_output_path(chosen, suffix, (suffix,))
        except AccessError as error:
            return reason_response(request._request, 400, error.code)
        finally:
            document_views.dialog_lock.release()
        try:
            with atomic_output(target) as temporary:
                (write_docx if data["format"] == "docx" else write_txt)(data["text"], temporary)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except OSError:
            return reason_response(request._request, 422, "save_failed")
        return Response({"saved": True, "name": target.name})
