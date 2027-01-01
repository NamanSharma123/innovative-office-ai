"""Settings and storage API. Sizes and counts only: no paths or file names are sent."""

import os
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.conf import settings
from django.http.response import HttpResponseBase
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import app_settings
from core.errors import error_response
from engine import maintenance
from engine import views as engine_views
from engine.service import EngineService
from jobs import views as job_views


class SettingsSerializer(serializers.Serializer[Any]):
    theme = serializers.ChoiceField(choices=app_settings.THEMES)
    retention_hours = serializers.IntegerField(
        min_value=app_settings.RETENTION_HOURS[0], max_value=app_settings.RETENTION_HOURS[1]
    )
    low_disk_gb = serializers.IntegerField(
        min_value=app_settings.LOW_DISK_GB[0], max_value=app_settings.LOW_DISK_GB[1]
    )
    autosave_minutes = serializers.IntegerField(
        min_value=app_settings.AUTOSAVE_MINUTES[0], max_value=app_settings.AUTOSAVE_MINUTES[1], required=False
    )
    live_autosave_seconds = serializers.ChoiceField(choices=app_settings.LIVE_AUTOSAVE_SECONDS, required=False)
    recovery_days = serializers.IntegerField(
        min_value=app_settings.RECOVERY_DAYS[0], max_value=app_settings.RECOVERY_DAYS[1], required=False
    )
    ribbon_compact = serializers.BooleanField(required=False)
    quick_access = serializers.ListField(child=serializers.CharField(max_length=40), required=False)
    ribbon_hidden = serializers.ListField(child=serializers.CharField(max_length=40), required=False)
    favorite_actions = serializers.ListField(child=serializers.CharField(max_length=40), required=False)
    favorite_templates = serializers.ListField(child=serializers.CharField(max_length=40), required=False)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        for name, limit in app_settings.LISTS.items():
            if name in data and app_settings.names(data[name], limit) is None:
                raise serializers.ValidationError(name)
        return data


class CategorySerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    bytes = serializers.IntegerField()
    removable_bytes = serializers.IntegerField()
    removable_items = serializers.IntegerField()


class StorageSerializer(serializers.Serializer[Any]):
    custom_location = serializers.BooleanField()
    free_bytes = serializers.IntegerField(allow_null=True)
    low_space = serializers.BooleanField()
    jobs_active = serializers.BooleanField()
    categories = CategorySerializer(many=True)


class CleanSerializer(serializers.Serializer[Any]):
    confirm = serializers.BooleanField()


class CleanResultSerializer(serializers.Serializer[Any]):
    freed_bytes = serializers.IntegerField()


def _data() -> Path:
    return Path(settings.IOAI_DATA_DIR)


class SettingsView(GenericAPIView[Any]):
    serializer_class = SettingsSerializer

    def get(self, request: Request) -> Response:
        return Response(asdict(app_settings.load(_data())))

    def post(self, request: Request) -> Response | HttpResponseBase:
        payload = self.get_serializer(data=request.data)
        if not payload.is_valid():
            return error_response(request._request, 400)
        # A field the page did not send keeps its current value.
        chosen = app_settings.AppSettings(**{**asdict(app_settings.load(_data())), **payload.validated_data})
        try:
            app_settings.save(_data(), chosen)
        except OSError:
            return error_response(request._request, 503)
        return Response(asdict(chosen))


def _context() -> tuple[EngineService, bool] | None:
    service, manager = engine_views.current_service(), job_views.current_manager()
    if service is None or manager is None:
        return None
    return service, manager.active_count() > 0


class StorageView(GenericAPIView[Any]):
    """How much the application stores, and what a cleanup would remove."""

    serializer_class = StorageSerializer

    def get(self, request: Request) -> Response | HttpResponseBase:
        context = _context()
        if context is None:
            return error_response(request._request, 503)
        service, active = context
        chosen = app_settings.load(_data())
        try:
            free: int | None = shutil.disk_usage(_data()).free
        except OSError:
            free = None
        categories = maintenance.usage(_data(), service.workcopies, chosen.retention_hours * 3600, active)
        return Response({
            "custom_location": bool(os.environ.get("IOAI_DATA_DIR")),
            "free_bytes": free,
            "low_space": free is not None and free < chosen.low_disk_gb * 1024**3,
            "jobs_active": active,
            "categories": [asdict(category) for category in categories],
        })


class StorageCleanView(GenericAPIView[Any]):
    serializer_class = CleanSerializer

    def post(self, request: Request) -> Response | HttpResponseBase:
        payload = self.get_serializer(data=request.data)
        if not payload.is_valid() or payload.validated_data["confirm"] is not True:
            return error_response(request._request, 400)
        context = _context()
        if context is None:
            return error_response(request._request, 503)
        service, active = context
        retention = app_settings.load(_data()).retention_hours * 3600
        freed = maintenance.clean(_data(), service.workcopies, retention, active)
        return Response({"freed_bytes": freed})
