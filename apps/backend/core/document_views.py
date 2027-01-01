"""The native file picker, reached through the authenticated API instead of a JavaScript bridge."""

import logging
import threading
from collections.abc import Callable
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core.document_access import GRANTS, AccessError
from core.errors import error_response
from core.logging_config import log_event

logger = logging.getLogger("ioai.documents")

# Returns the chosen path, or None if the user cancelled.
FilePicker = Callable[[], str | None]

# Takes the required suffix, and optionally a proposed name; returns the chosen destination, or None if cancelled.
SavePicker = Callable[..., str | None]

_picker: FilePicker | None = None
_image_picker: FilePicker | None = None
_any_picker: FilePicker | None = None
_media_picker: FilePicker | None = None
_many_picker: Callable[[], list[str]] | None = None
_translation_picker: FilePicker | None = None
_text_picker: FilePicker | None = None
_save_picker: SavePicker | None = None
_signed_picker: SavePicker | None = None
# One operating system dialog at a time.
dialog_lock = threading.Lock()


def file_picker() -> FilePicker | None:
    return _picker


def image_picker() -> FilePicker | None:
    return _image_picker


def set_image_picker(picker: FilePicker | None) -> None:
    global _image_picker
    _image_picker = picker


def media_picker() -> FilePicker | None:
    return _media_picker


def set_media_picker(picker: FilePicker | None) -> None:
    """Sound and video files, for slides."""
    global _media_picker
    _media_picker = picker


def any_picker() -> FilePicker | None:
    """For the Locker: every type the application may lock, and locked files."""
    return _any_picker


def set_any_picker(picker: FilePicker | None) -> None:
    global _any_picker
    _any_picker = picker


def many_picker() -> Callable[[], list[str]] | None:
    """For the Locker vault: several files at once. An empty list if the user cancelled."""
    return _many_picker


def set_many_picker(picker: Callable[[], list[str]] | None) -> None:
    global _many_picker
    _many_picker = picker


def translation_picker() -> FilePicker | None:
    """For the translator: the document types it can read."""
    return _translation_picker


def set_translation_picker(picker: FilePicker | None) -> None:
    global _translation_picker
    _translation_picker = picker


def text_picker() -> FilePicker | None:
    """For the assistant: documents whose text can be read."""
    return _text_picker


def set_text_picker(picker: FilePicker | None) -> None:
    global _text_picker
    _text_picker = picker


def signed_picker() -> SavePicker | None:
    """For licences and signed packages: takes the one suffix to show."""
    return _signed_picker


def set_signed_picker(picker: SavePicker | None) -> None:
    global _signed_picker
    _signed_picker = picker


def save_picker() -> SavePicker | None:
    return _save_picker


def set_save_picker(picker: SavePicker | None) -> None:
    global _save_picker
    _save_picker = picker


def set_file_picker(picker: FilePicker | None) -> None:
    """Registered by the desktop shell only; without it the endpoint reports that it is unavailable."""
    global _picker
    _picker = picker


class PickedDocumentSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    name = serializers.CharField()


class PickResultSerializer(serializers.Serializer[Any]):
    selected = serializers.BooleanField()
    document = PickedDocumentSerializer(allow_null=True)


class DocumentPickView(GenericAPIView[Any]):
    """Shows the operating system file picker. Takes no input: a client can never name a path."""

    serializer_class = PickResultSerializer

    def post(self, request: Request) -> Any:
        picker = _picker
        if picker is None:
            return error_response(request._request, 503)
        if not dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
            if chosen is None:
                return Response(self.get_serializer({"selected": False, "document": None}).data)
            grant = GRANTS.grant(chosen)
        except AccessError as error:
            log_event(logger, "document_refused", logging.WARNING, error_code=error.code)
            return error_response(request._request, 400)
        finally:
            dialog_lock.release()
        document = {"id": grant.document_id, "name": grant.name}
        return Response(self.get_serializer({"selected": True, "document": document}).data)
