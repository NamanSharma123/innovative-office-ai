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

from core import __version__, document_views, editions, offline, update_install
from core.errors import error_response, reason_response
from core.logging_config import log_event
from core.signed import SignedError
from core.updates import version_tuple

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


class UpdateSerializer(serializers.Serializer[Any]):
    version = serializers.CharField()
    size = serializers.IntegerField()
    notes = serializers.CharField(allow_blank=True)


class OfflineStateSerializer(serializers.Serializer[Any]):
    installation_id = serializers.CharField()
    keys_configured = serializers.BooleanField()
    editions = serializers.DictField(child=serializers.ListField(child=serializers.CharField()))
    license = LicenseStateSerializer()
    models = ModelSerializer(many=True)
    version = serializers.CharField()
    staged_update = UpdateSerializer(allow_null=True)
    update_can_install = serializers.BooleanField()
    update_scheduled = serializers.CharField(allow_null=True)
    going_back = serializers.BooleanField()
    previous_version = serializers.CharField(allow_null=True)


class ImportSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=["license", "update", "model-pack"])


class ImportResultSerializer(serializers.Serializer[Any]):
    imported = serializers.BooleanField()


class InstallUpdateSerializer(serializers.Serializer[Any]):
    confirm = serializers.BooleanField()


class ScheduledSerializer(serializers.Serializer[Any]):
    version = serializers.CharField()


class RemoveSerializer(serializers.Serializer[Any]):
    id = serializers.CharField(max_length=61)


def _data() -> Path:
    return Path(settings.IOAI_DATA_DIR)


def _newer(update: dict[str, Any] | None) -> dict[str, Any] | None:
    """A kept update is only offered while it is newer than this program, for example not after installing it."""
    try:
        return update if update and version_tuple(update["version"]) > version_tuple(__version__) else None
    except SignedError:
        return None


def state(data: Path) -> dict[str, Any]:
    result, reason = offline.current_license(data)
    available = psutil.virtual_memory().available // (1024 * 1024)
    return {
        "installation_id": offline.installation_id(data),
        "keys_configured": editions.enforced(),
        "editions": {name: list(features) for name, features in editions.EDITIONS.items()},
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
        "version": __version__,
        "staged_update": _newer(offline.staged_update(data)),
        "update_can_install": update_install.installed_root() is not None,
        "update_scheduled": update_install.scheduled(),
        "going_back": update_install.going_back(),
        "previous_version": update_install.previous_version(data, __version__),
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
        # A new import would delete the unpacked files that the waiting installer is going to use.
        if kind == "update" and update_install.scheduled():
            return reason_response(request._request, 422, "update_scheduled")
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


class UpdateInstallView(GenericAPIView[Any]):
    serializer_class = ScheduledSerializer

    def prepare(self, data: Path, version: str) -> str:
        return update_install.schedule(data, version)

    def post(self, request: Request) -> Any:
        payload = InstallUpdateSerializer(data=request.data)
        if not payload.is_valid() or not payload.validated_data["confirm"]:
            return error_response(request._request, 400)
        # One at a time with imports, which replace the files this reads.
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            version = self.prepare(_data(), __version__)
        except SignedError as error:
            log_event(logger, "update_install_refused", logging.WARNING, error_code=error.code)
            return reason_response(request._request, 422, error.code)
        except OSError:
            return reason_response(request._request, 500, "install_failed")
        finally:
            document_views.dialog_lock.release()
        log_event(logger, "update_scheduled")
        return Response({"version": version})


class UpdateBackView(UpdateInstallView):
    def prepare(self, data: Path, version: str) -> str:
        return update_install.go_back(data, version)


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
