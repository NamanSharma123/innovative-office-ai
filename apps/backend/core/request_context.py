"""Server-generated request correlation ID. Client-supplied IDs are never trusted."""

import uuid

from django.http import HttpRequest

META_KEY = "ioai.request_id"


def assign_request_id(request: HttpRequest) -> str:
    request_id = uuid.uuid4().hex
    request.META[META_KEY] = request_id
    return request_id


def request_id_of(request: HttpRequest | None) -> str:
    if request is None:
        return uuid.uuid4().hex
    existing = request.META.get(META_KEY)
    return str(existing) if existing else assign_request_id(request)
