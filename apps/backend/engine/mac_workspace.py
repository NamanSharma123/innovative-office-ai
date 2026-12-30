"""Darwin-only draft operations. The renderer never receives picked files."""

import hashlib
import re
import secrets
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from django.conf import settings
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.errors import error_response
from core.private_dirs import ensure_private_directory
from engine import mac_documents as office
from jobs.recent import record_export

STYLES = ("plain", "heading", "bold")
COPIES = ("list", "checkpoint", "restore", "remove")
_LOCK = threading.Lock()
_COPY_LOCK = threading.Lock()
_exports: OrderedDict[tuple[str, bytes], dict[str, Any]] = OrderedDict()


class Draft(serializers.Serializer[Any]):
    operation = serializers.ChoiceField(choices=[*COPIES, "preview", "save", "pdf", "resume"])
    kind = serializers.ChoiceField(choices=office.KINDS, default="writer")
    page = serializers.IntegerField(min_value=0, max_value=29, default=0)
    format = serializers.ChoiceField(choices=STYLES, default="plain")
    document = serializers.RegexField("^[a-f0-9]{32}$", required=False)
    text = serializers.CharField(max_length=50000, trim_whitespace=False, required=False)


def _decode(path: Path) -> dict[str, Any]:
    data = office.read(path, 200002)
    if len(data) < 3 or data[0] >= 3 or data[1] >= 96:
        raise ValueError("invalid copy")
    # Original macOS copies use codes 0-2 and page 0-29. Upper bits carry the new formatting choice.
    kind, page, style = office.KINDS[data[0]], data[1] % 32, STYLES[data[1] // 32]
    text = data[2:].decode()
    office.validate(kind, text, page, style)
    return {"kind": kind, "text": text, "page": page, "format": style}


def recovery(root: Path, op: str, key: str, kind: str, text: str, page: int, style: str) -> dict[str, Any]:
    with _COPY_LOCK:
        folder = ensure_private_directory(root / "draft-recovery", check_contents=True)
        paths = list(folder.glob("*.draft"))
        if op == "list":
            items: list[dict[str, Any]] = []
            for path in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
                if not re.fullmatch("[a-f0-9]{32}", path.stem):
                    continue
                try:
                    name = _decode(path)["kind"]
                except (ValueError, OSError):
                    name = "damaged"
                items.append({"document": path.stem, "kind": name, "modified": int(path.stat().st_mtime * 1000)})
            return {"result": "list", "copies": items}
        overwrite = bool(key)
        if not key and op == "checkpoint":
            if len(paths) >= 20:
                return {"result": "full"}
            key = secrets.token_hex(16)
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise ValueError("invalid ID")
        target = folder / (key + ".draft")
        if op == "remove":
            target.unlink()
            return {"result": "removed"}
        if overwrite:
            saved = _decode(target)
            if op == "restore":
                return {"result": "restore", **saved}
            if kind != saved["kind"]:
                raise ValueError("wrong kind")
        if op != "checkpoint":
            raise ValueError("unknown operation")
        office.validate(kind, text, page, style)
        with atomic_output(target, overwrite=overwrite) as temp:
            temp.write_bytes(bytes([office.KINDS.index(kind), page + 32 * STYLES.index(style)]) + text.encode())
        return {"result": "checkpoint", "document": key}


def export(op: str, kind: str, text: str, page: int, style: str) -> Response:
    suffix = ".pdf" if op == "pdf" else office.EXT[kind]
    if op != "resume":
        office.validate(kind, text, page, style)
    if op == "preview":
        return Response({"result": "preview", "png": office.render(kind, text, page, style)[1]})
    picker = document_views.signed_picker() if op == "resume" else document_views.save_picker()
    if not picker or not document_views.dialog_lock.acquire(blocking=False):
        return Response({"result": "busy"})
    try:
        chosen = picker(suffix)
    finally:
        document_views.dialog_lock.release()
    if not chosen:
        return Response({"result": "cancelled"})
    if op == "resume":
        source = validate_document_path(chosen, (suffix,))
        snapshot = _exports.get((kind, hashlib.sha256(office.read(source)).digest()))
        return Response({"result": "restore", **snapshot} if snapshot else {"result": "unknown"})
    target = validate_output_path(chosen, suffix)
    data, png = office.render(kind, text, page, style, op == "pdf")
    with atomic_output(target) as temporary:
        temporary.write_bytes(data)
    record_export(target)
    if op == "save":
        key = (kind, hashlib.sha256(data).digest())
        _exports[key] = {"kind": kind, "text": text, "page": page, "format": style}
        _exports.move_to_end(key)
        while len(_exports) > 10:
            _exports.popitem(last=False)
    return Response({"result": "saved", "name": target.name, "png": png})


class Workspace(GenericAPIView):
    serializer_class = Draft

    def get(self, request: Request) -> Response:
        return Response({"available": office.available()})

    def post(self, request: Request) -> Any:
        form = Draft(data=request.data)
        if not form.is_valid():
            return error_response(request._request, 400)
        data = form.validated_data
        op = data["operation"]
        args = (data["kind"], data.get("text", ""), data["page"], data["format"])
        try:
            if op in COPIES:
                root = Path(settings.IOAI_DATA_DIR)
                return Response(recovery(root, op, data.get("document", ""), *args))
            refused = editions.refusal(request, "office")
            if refused is not None:
                return refused
            if not office.available():
                return Response({"result": "unavailable"})
            if not _LOCK.acquire(blocking=False):
                return Response({"result": "busy"})
            try:
                return export(op, *args)
            finally:
                _LOCK.release()
        except (AccessError, FileExistsError):
            return Response({"result": "refused"})
        except (OSError, ValueError, subprocess.SubprocessError):
            return error_response(request._request, 503)
