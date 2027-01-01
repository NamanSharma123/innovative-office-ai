"""Job API. Parameters, results with paths and idempotency keys are never returned."""

import re
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core.errors import error_response
from jobs.kinds import BACKUP_KIND
from jobs.manager import JOB_ID, IdempotencyConflict, JobManager, QueueFull
from jobs.models import Job, JobState

LIST_LIMIT = 50
MAX_PAGE = 99
_MEASURES = ("pages", "files", "input_bytes", "output_bytes")
_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9_-]{8,64}")
_FIELDS = (
    "id", "kind", "state", "cancel_requested", "progress", "error_code", "created_at", "started_at", "finished_at"
)
# Loaded to derive `notice`; never serialised.
_LOADED = (*_FIELDS, "result")

_manager: JobManager | None = None


def set_manager(manager: JobManager | None) -> None:
    global _manager
    _manager = manager


def current_manager() -> JobManager | None:
    return _manager


class JobSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    kind = serializers.CharField()
    state = serializers.ChoiceField(choices=JobState.values)
    cancel_requested = serializers.BooleanField()
    progress = serializers.IntegerField(min_value=0, max_value=100)
    error_code = serializers.CharField(allow_blank=True)
    notice = serializers.SerializerMethodField()
    measures = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField()
    started_at = serializers.DateTimeField(allow_null=True)
    finished_at = serializers.DateTimeField(allow_null=True)

    def get_notice(self, job: Job) -> str:
        """A fixed code for a succeeded job that needs attention. The result itself is never returned."""
        result = job.result if isinstance(job.result, dict) else {}
        return "editor_not_started" if result.get("editor_started") is False else ""


    def get_measures(self, job: Job) -> dict[str, int]:
        """Sizes and counts only, so that a PDF result can be reported without names or paths."""
        result = job.result if isinstance(job.result, dict) else {}
        return {key: result[key] for key in _MEASURES if type(result.get(key)) is int}


class JobAcceptedSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField()


def _serialize(job: Job) -> dict[str, Any]:
    return dict(JobSerializer(job).data)


class JobListView(ListAPIView[Any]):
    """The newest jobs, 50 to a page. A page after the last one is empty."""

    serializer_class = JobSerializer

    def get_queryset(self) -> Any:
        start = (self.kwargs.get("page", 1) - 1) * LIST_LIMIT
        return Job.objects.only(*_LOADED).order_by("-created_at", "-pk")[start:start + LIST_LIMIT]

    def get(self, request: Request, *args: Any, **kwargs: Any) -> Any:
        if _manager is None:
            return error_response(request._request, 503)
        if not 1 <= kwargs.get("page", 1) <= MAX_PAGE:
            return error_response(request._request, 404)
        return super().get(request, *args, **kwargs)


class JobDetailView(GenericAPIView[Any]):
    serializer_class = JobSerializer

    def get(self, request: Request, job_id: str) -> Any:
        if _manager is None:
            return error_response(request._request, 503)
        job = Job.objects.only(*_LOADED).filter(pk=job_id).first() if JOB_ID.fullmatch(job_id) else None
        if job is None:
            return error_response(request._request, 404)
        return Response(_serialize(job))


class JobCancelView(GenericAPIView[Any]):
    """Requests cancellation. The reply shows whether it is already confirmed (state `cancelled`)."""

    serializer_class = JobSerializer

    def post(self, request: Request, job_id: str) -> Any:
        if _manager is None:
            return error_response(request._request, 503)
        job = _manager.cancel(job_id) if JOB_ID.fullmatch(job_id) else None
        if job is None:
            return error_response(request._request, 404)
        return Response(_serialize(job), status=202)


class DatabaseBackupView(GenericAPIView[Any]):
    """Starts a backup of the application database. It does not include user documents."""

    serializer_class = JobAcceptedSerializer

    def post(self, request: Request) -> Any:
        if _manager is None:
            return error_response(request._request, 503)
        key = request.headers.get("Idempotency-Key")
        if key is not None and not _IDEMPOTENCY_KEY.fullmatch(key):
            return error_response(request._request, 400)
        try:
            job = _manager.submit(BACKUP_KIND, idempotency_key=key)
        except QueueFull:
            response = error_response(request._request, 429)
            response["Retry-After"] = "5"
            return response
        except IdempotencyConflict:
            return error_response(request._request, 409)
        return Response({"job_id": job.pk}, status=202)
