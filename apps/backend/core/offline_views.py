"""Licence, update and model API. Files are chosen in the operating system's dialog; no path is sent to the page."""

import logging
from pathlib import Path
from typing import Any

import psutil
from django.conf import settings
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import __version__, document_views, offline, signed
from core.errors import error_response, reason_response
from core.logging_config import log_event
from core.signed import SignedError

logger = logging.getLogger("ioai.offline")


class LicenseStateSerializer(serializers.Serializer[Any]):
    state = serializers.CharField()
    customer = serializers.CharField(allow_null=True)
    edition = serializers.CharField(allow_null=True)
    expires = serializers.CharField(allow_null=True)
    features = serializers.ListField(child=serializers.CharField())


class ModelSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    name = serializers.CharField()
    task = serializers.CharField()
    languages = serializers.ListField(child=serializers.CharField())
    ram_mb = serializers.IntegerField()
    license = serializers.CharField()
    version = serializers.CharField()
    enough_memory = serializers.BooleanField()


class OfflineStateSerializer(serializers.Serializer[Any]):
    installation_id = serializers.CharField()
    keys_configured = serializers.BooleanField()
    license = LicenseStateSerializer()
    models = ModelSerializer(many=True)
    staged_update = serializers.CharField(allow_null=True)


class ImportSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=["license", "update", "model-pack"])


class ImportResultSerializer(serializers.Serializer[Any]):
    imported = serializers.BooleanField()


class RemoveSerializer(serializers.Serializer[Any]):
    id = serializers.CharField(max_length=61)


def _data() -> Path:
    return Path(settings.IOAI_DATA_DIR)


def state(data: Path) -> dict[str, Any]:
    result, reason = offline.current_license(data)
    available = psutil.virtual_memory().available // (1024 * 1024)
    return {
        "installation_id": offline.installation_id(data),
        "keys_configured": bool(signed.TRUSTED_KEYS),
        "license": {
            "state": reason or "valid",
            "customer": result.customer if result else None,
            "edition": result.edition if result else None,
            "expires": result.expires.isoformat() if result and result.expires else None,
            "features": sorted(result.features) if result else [],
        },
        # Memory free now; a model needing more is not to be loaded.
        "models": [
            {**model, "enough_memory": model["ram_mb"] <= available} for model in offline.installed_models(data)
        ],
        "staged_update": offline.staged_update(data),
    }


class OfflineStateView(GenericAPIView[Any]):
    serializer_class = OfflineStateSerializer

    def get(self, request: Request) -> Any:
        try:
            return Response(state(_data()))
        except OSError:
            return error_response(request._request, 503)


class OfflineImportView(GenericAPIView[Any]):
    serializer_class = ImportResultSerializer

    def post(self, request: Request) -> Any:
        payload = ImportSerializer(data=request.data)
        if not payload.is_valid():
            return error_response(request._request, 400)
        kind = payload.validated_data["kind"]
        picker = document_views.signed_picker()
        if picker is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        suffix = offline.LICENSE_SUFFIX if kind == "license" else offline.MANIFEST_SUFFIX
        try:
            chosen = picker(suffix)
            if chosen is None:
                return Response({"imported": False})
            source = Path(chosen)
            if source.suffix.lower() != suffix or chosen.startswith(("\\\\", "//")):
                return reason_response(request._request, 400, "unsupported_type")
            if kind == "license":
                offline.import_license(_data(), source)
            elif kind == "update":
                offline.import_update(_data(), source, __version__)
            else:
                offline.import_model(_data(), source, __version__)
        except SignedError as error:
            log_event(logger, "offline_import_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 422, error.code)
        except OSError:
            return reason_response(request._request, 500, "import_failed")
        finally:
            document_views.dialog_lock.release()
        log_event(logger, "offline_imported")
        return Response({"imported": True})


class ModelRemoveView(GenericAPIView[Any]):
    serializer_class = RemoveSerializer

    def post(self, request: Request) -> Any:
        payload = RemoveSerializer(data=request.data)
        if not payload.is_valid():
            return error_response(request._request, 400)
        try:
            removed = offline.remove_model(_data(), payload.validated_data["id"])
        except OSError:
            return reason_response(request._request, 500, "remove_failed")
        if not removed:
            return error_response(request._request, 404)
        return Response({"id": payload.validated_data["id"]})
