"""The user's own templates on this Mac: encrypted copies of documents that this application's editor made."""

from __future__ import annotations

import base64
import io
import json
import re
import secrets
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from PIL import Image
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import editions
from core.atomic import atomic_output
from core.document_access import AccessError
from core.errors import error_response
from core.private_dirs import ensure_private_directory
from engine import mac_checkpoints as checkpoints
from engine import mac_documents as office
from engine.text_documents import clean

LIMIT = 50
_DOCUMENT = 8388608
_PICTURE = 262144
_NAME = re.compile(r"[^\x00-\x1f/\\:]{1,60}")


def thumbnail(png: bytes) -> bytes:
    with Image.open(io.BytesIO(png), formats=("PNG",)) as picture:
        small = picture.convert("RGB")
        small.thumbnail((320, 320))
        out = io.BytesIO()
        small.save(out, "PNG", optimize=True)
    return out.getvalue()


class Store:
    def __init__(self, root: Path):
        self.folder = ensure_private_directory(root / "templates", check_contents=True)

    def _path(self, kind: str, uid: str) -> Path:
        if kind not in office.KINDS or not re.fullmatch("[0-9a-f]{32}", uid):
            raise ValueError
        return self.folder / f"{kind}-{uid}.template"

    def _seal(self, path: Path, name: str, picture: bytes, document: bytes, *, new: bool) -> None:
        head = json.dumps({"name": name, "picture": len(picture)}).encode()
        payload = len(head).to_bytes(4, "big") + head + picture + document
        nonce = secrets.token_bytes(12)
        with atomic_output(path, overwrite=not new) as temporary:
            temporary.write_bytes(nonce + AESGCM(checkpoints.key(new)).encrypt(nonce, payload, bytes(path)))

    def _open(self, path: Path) -> tuple[str, bytes, bytes]:
        data = office.read(path, _DOCUMENT + _PICTURE + 1024)
        try:
            payload = AESGCM(checkpoints.key(False)).decrypt(data[:12], data[12:], bytes(path))
            size = int.from_bytes(payload[:4], "big")
            head = json.loads(payload[4:4 + size])
            start = 4 + size + int(head["picture"])
            return str(head["name"]), payload[start:], payload[4 + size:start]
        except (InvalidTag, KeyError, TypeError) as error:
            raise ValueError("damaged template") from error

    def add(self, kind: str, name: str, document: bytes, picture: bytes) -> str:
        name = name.strip()
        if not _NAME.fullmatch(name) or clean(name) != name or not 0 < len(document) <= _DOCUMENT:
            raise ValueError
        if len(list(self.folder.glob("*.template"))) >= LIMIT:
            raise ValueError("too many templates")
        small = thumbnail(picture)
        uid = secrets.token_hex(16)
        self._seal(self._path(kind, uid), name, small if len(small) <= _PICTURE else b"", document, new=True)
        return uid

    def read(self, kind: str, uid: str) -> tuple[str, bytes]:
        name, document, _ = self._open(self._path(kind, uid))
        checkpoints.validate(kind, document)
        return name, document

    def rename(self, kind: str, uid: str, name: str) -> None:
        name = name.strip()
        if not _NAME.fullmatch(name) or clean(name) != name:
            raise ValueError
        path = self._path(kind, uid)
        _, document, picture = self._open(path)
        self._seal(path, name, picture, document, new=False)

    def remove(self, kind: str, uid: str) -> None:
        self._open(self._path(kind, uid))
        self._path(kind, uid).unlink()

    def entries(self) -> tuple[list[dict[str, Any]], int]:
        found, blocked = [], 0
        for path in sorted(self.folder.glob("*.template"), key=lambda item: item.stat().st_mtime, reverse=True)[:LIMIT]:
            kind, _, uid = path.stem.partition("-")
            try:
                name, _, picture = self._open(self._path(kind, uid))
            except (OSError, ValueError):
                blocked += 1
                continue
            found.append({"kind": kind, "template": uid, "name": name, "png": base64.b64encode(picture).decode()})
        return found, blocked


class TemplateInput(serializers.Serializer[Any]):
    operation = serializers.ChoiceField(choices=["list", "rename", "remove", "export", "import"])
    kind = serializers.ChoiceField(choices=office.KINDS, default="writer")
    template = serializers.RegexField(r"^[0-9a-f]{32}$", required=False)
    name = serializers.CharField(max_length=60, required=False)


def dispatch(data: dict[str, Any]) -> dict[str, Any]:
    from engine import mac_live
    from jobs.recent import record_export

    store = Store(Path(settings.IOAI_DATA_DIR))
    kind, uid, operation = data["kind"], data.get("template", ""), data["operation"]
    suffix = office.EXT[kind]
    if operation == "list":
        templates, blocked = store.entries()
        return {"result": "ok", "templates": templates, "blocked": blocked}
    if operation == "rename":
        store.rename(kind, uid, data.get("name", ""))
    elif operation == "remove":
        store.remove(kind, uid)
    elif operation == "export":
        name, document = store.read(kind, uid)
        target = mac_live.pick("save", suffix, name)
        if target is None:
            return {"result": "cancelled"}
        with atomic_output(target) as file:
            file.write_bytes(document)
        # The receipt lets this Mac open the file, or import it, later.
        checkpoints.Store(Path(settings.IOAI_DATA_DIR)).receipt(kind, document, issue=True)
        record_export(target)
        return {"result": "ok", "name": target.name}
    else:
        source = mac_live.pick("resume", suffix)
        if source is None:
            return {"result": "cancelled"}
        # The same rule as opening a file: only what this Mac's editor wrote, unchanged.
        document = mac_live.own_file(kind, source)
        if document is None:
            return {"result": "unknown"}
        checkpoints.validate(kind, document)
        picture = mac_live.first_page(kind, document)
        store.add(kind, re.sub(r"[\x00-\x1f/\\:]", " ", source.stem)[:60].strip() or "Template", document, picture)
    return {"result": "ok"}


class TemplatesView(GenericAPIView[Any]):
    serializer_class = TemplateInput

    def post(self, request: Request) -> Response:
        form = TemplateInput(data=request.data)
        if not form.is_valid():
            return error_response(request._request, 400)
        refused = editions.refusal(request, "office")
        if refused is not None:
            return refused
        from engine import mac_live

        with mac_live.guard:
            try:
                return Response(dispatch(form.validated_data))
            except (AccessError, ValueError, FileExistsError):
                return Response({"result": "refused"})
            except OSError:
                return Response({"result": "failed"})
