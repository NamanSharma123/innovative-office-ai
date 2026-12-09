"""Locker API. Files come from the operating system's dialogs. The password is used once and never stored or logged."""

import logging
from pathlib import Path
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions, locker
from core.document_access import ALLOWED_SUFFIXES, GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from core.logging_config import log_event

logger = logging.getLogger("ioai.locker")

# What may be locked: the document and picture types the application knows, and plain text.
LOCKABLE = (*ALLOWED_SUFFIXES, ".png", ".jpg", ".jpeg", ".txt", ".zip")


class LockerPickSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=["plain", "locked"])


class LockerRunSerializer(serializers.Serializer[Any]):
    operation = serializers.ChoiceField(choices=["lock", "unlock"])
    document = serializers.CharField(max_length=64)
    password = serializers.CharField(max_length=200, trim_whitespace=False)


class LockerResultSerializer(serializers.Serializer[Any]):
    saved = serializers.BooleanField()
    name = serializers.CharField(allow_null=True)


def _data(serializer: type[serializers.Serializer[Any]], request: Request) -> dict[str, Any] | None:
    if not isinstance(request.data, dict):
        return None
    instance = serializer(data=request.data)
    if set(request.data) - set(instance.fields) or not instance.is_valid():
        return None
    return dict(instance.validated_data)


class LockerPickView(GenericAPIView[Any]):
    serializer_class = document_views.PickResultSerializer

    def post(self, request: Request) -> Any:
        data = _data(LockerPickSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        picker = document_views.any_picker()
        if picker is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
            if chosen is None:
                return Response({"selected": False, "document": None})
            grant = GRANTS.grant(chosen, LOCKABLE if data["kind"] == "plain" else (locker.SUFFIX,))
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 400, error.code)
        finally:
            document_views.dialog_lock.release()
        return Response({"selected": True, "document": {"id": grant.document_id, "name": grant.name}})


class LockerRunView(GenericAPIView[Any]):
    """Asks where to save, then locks or unlocks. Done in the request so the password reaches no job record."""

    serializer_class = LockerResultSerializer

    def post(self, request: Request) -> Any:
        data = _data(LockerRunSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        # Unlocking gives people their own files back, so it never needs a licence.
        refused = editions.refusal(request, "locker") if data["operation"] == "lock" else None
        if refused is not None:
            return refused
        saver = document_views.save_picker()
        if saver is None:
            return error_response(request._request, 503)
        locking = data["operation"] == "lock"
        try:
            source = Path(GRANTS.resolve(data["document"]))
            if locking and len(data["password"]) < locker.MIN_PASSWORD:
                raise locker.LockerError("password_too_short")
            suffix = locker.SUFFIX if locking else locker.original_suffix(source)
            if locking == (source.suffix.lower() == locker.SUFFIX) or suffix not in (*LOCKABLE, locker.SUFFIX):
                raise locker.LockerError("unsupported_type")
            if not document_views.dialog_lock.acquire(blocking=False):
                return error_response(request._request, 429)
            try:
                chosen = saver(suffix)
            finally:
                document_views.dialog_lock.release()
            if chosen is None:
                return Response({"saved": False, "name": None})
            target = validate_output_path(chosen, suffix, (suffix,))
            (locker.lock if locking else locker.unlock)(source, target, data["password"])
        except AccessError as error:
            status = 409 if error.code == "target_exists" else 404 if error.code == "unknown_document" else 400
            return reason_response(request._request, status, error.code)
        except locker.LockerError as error:
            return reason_response(request._request, 422, error.code)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        log_event(logger, "locker_done")
        return Response({"saved": True, "name": target.name})
