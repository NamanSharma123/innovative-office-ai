"""Bounded LibreOfficeKit sessions for local drafts. No public path, raw UNO or document upload."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import re
import secrets
import socket
import subprocess
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
from django.conf import settings
from PIL import Image
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.errors import error_response
from engine import mac_checkpoints as checkpoints
from engine import mac_documents as office
from engine import ocr_views
from engine.pdf import IMAGE_SUFFIXES
from engine.text_documents import clean
from jobs.recent import record_export
from jobs.registry import JobFailed

_COMMON = frozenset(
    [
        "view",
        "selection",
        "click",
        "drag",
        "key",
        "text",
        "image",
        "all",
        "copy",
        "cut",
        "paste",
        "undo",
        "redo",
        "bold",
        "italic",
        "underline",
        "strike",
        "superscript",
        "subscript",
        "clearformat",
        "font",
        "size",
        "part",
        "save",
        "pdf",
    ]
)
_ALLOWED = {
    "writer": _COMMON
    | set(
        [
            "left",
            "center",
            "right",
            "justify",
            "bullets",
            "numbers",
            "table",
            "color",
            "indent",
            "outdent",
            "single",
            "double",
            "pagebreak",
            "style",
            "find",
            "replace",
            "paper",
        ]
    ),
    "sheets": _COMMON
    | set(
        [
            "sheet",
            "addsheet",
            "aggregate",
            "addrow",
            "addcolumn",
            "chart",
            "sortup",
            "sortdown",
            "filter",
            "percent",
            "currency",
            "merge",
            "wrap",
            "decimalup",
            "decimaldown",
            "dateformat",
            "left",
            "center",
            "right",
            "find",
            "replace",
        ]
    ),
    "slides": _COMMON
    | set(
        [
            "left",
            "center",
            "right",
            "bullets",
            "numbers",
            "up",
            "down",
            "newslide",
            "duplicate",
            "delete",
            "layout",
            "front",
            "back",
        ]
    ),
}
_FONTS = (
    "Liberation Serif",
    "Liberation Sans",
    "Arial",
    "Times New Roman",
    "Georgia",
    "Helvetica",
    "Courier New",
    "Verdana",
    "Kohinoor Devanagari",
)
_KEYS = {
    "ArrowDown": 1024,
    "ArrowUp": 1025,
    "ArrowLeft": 1026,
    "ArrowRight": 1027,
    "Home": 1028,
    "End": 1029,
    "Enter": 1280,
    "Escape": 1281,
    "Tab": 1282,
    "Backspace": 1283,
    "Delete": 1286,
}
_guard = threading.Lock()
print_pdf: Callable[[bytes], bool] | None = None
_sessions: dict[str, Session] = {}
_saved: OrderedDict[tuple[str, bytes], bytes] = OrderedDict()


def encode(kind: str, op: str, text: str, box: list[int]) -> tuple[list[int], bytes]:
    """Translate a small set of typed operations. Never pass user-supplied dispatch JSON."""
    if op not in _ALLOWED[kind] or len(box) != 4 or any(type(n) is not int or not 0 <= n <= 50000 for n in box):
        raise ValueError
    a, b, c, _ = box
    args: dict[str, Any] = {}
    if op == "aggregate":
        # Only canonical single-column ranges. Never forward raw formula input.
        from engine import formulas

        match = re.fullmatch(
            r"=(SUM|AVERAGE|COUNT|COUNTA|MIN|MAX)\(([A-Z]{1,3})([1-9][0-9]{0,6}):\2([1-9][0-9]{0,6})\)", text)
        if not match:
            raise ValueError
        fn, column, first, last = match.groups()
        try:
            built = formulas.build(formulas.Spec(fn.lower(), column, int(first), int(last), ()))
        except formulas.FormulaError as error:
            raise ValueError from error
        return box, built.encode("ascii")
    if op == "text":
        if not text or len(text) > 8192 or clean(text) != text:
            raise ValueError
        if kind == "sheets" and any(
            cell.lstrip().startswith(("=", "+", "@")) for row in text.splitlines() for cell in row.split("\t")
        ):
            raise ValueError
        return box, text.encode()
    if op == "addsheet":
        if not 1 <= a <= 30 or not re.fullmatch(r"[a-zA-Z0-9_ \u0900-\u097f-]{1,31}", text) or not text.strip():
            raise ValueError
        args = {"Name": {"type": "string", "value": text}, "Index": {"type": "long", "value": a}}
    elif op == "key":
        if text not in _KEYS:
            raise ValueError
        box = [_KEYS[text], 0, 0, 0]
    elif op == "click" and c not in (1, 2):
        raise ValueError
    elif op in ("find", "replace"):
        needle, _, value = text.partition("\n")
        if not needle.strip() or len(text) > 512 or clean(text) != text or "\n" in value:
            raise ValueError
        if kind == "sheets" and op == "replace" and not re.fullmatch(r"[\w ]{1,128}", value):
            raise ValueError
        args = {
            "SearchItem.SearchString": {"type": "string", "value": needle},
            "SearchItem.ReplaceString": {"type": "string", "value": value},
            "SearchItem.Command": {"type": "unsigned short", "value": 3 if op == "replace" else 0},
            "SearchItem.AlgorithmType": {"type": "short", "value": 0},
        }
    elif op == "style":
        if text not in ("Standard", "Heading 1", "Heading 2", "Title", "Subtitle", "Text Body"):
            raise ValueError
        args = {
            "Style": {"type": "string", "value": text},
            "FamilyName": {"type": "string", "value": "ParagraphStyles"},
        }
    elif op == "paper":
        if (a, b) not in ((21000, 29700), (21590, 27940), (14800, 21000)):
            raise ValueError
        args = {
            "AttributePageSize.Width": {"type": "long", "value": a},
            "AttributePageSize.Height": {"type": "long", "value": b},
        }
    elif op == "font":
        if text not in _FONTS:
            raise ValueError
        args["CharFontName.FamilyName"] = {"type": "string", "value": text}
    elif op == "size":
        if not 6 <= a <= 96:
            raise ValueError
        args["FontHeight.Height"] = {"type": "float", "value": a}
    elif op == "color":
        if a > 5:
            raise ValueError
        args["Color"] = {"type": "long", "value": [0, 0x2048B0, 0xAD2525, 0x187954, 0x7437A1, 0xB55508][a]}
    elif op == "table":
        if not 1 <= a <= 12 or not 1 <= b <= 20:
            raise ValueError
        args = {"Columns": {"type": "long", "value": a}, "Rows": {"type": "long", "value": b}}
    elif op == "layout":
        if a not in (0, 1, 3, 19, 20):
            raise ValueError
        args["WhatLayout"] = {"type": "long", "value": a}
    return box, json.dumps(args).encode() if args else b""


def _state(data: bytes) -> dict[str, str]:
    fields = data.decode().split("\0")
    if len(fields) % 2 != 1 or fields[-1] or len(fields) > 129:
        raise OSError
    return dict(zip(fields[:-1:2], fields[1::2], strict=True))


class Session:
    def __init__(self, kind: str, text: str, page: int, style: str, saved: bytes | None = None):
        office.validate(kind, text if text.strip() else "x" + text, page, style)
        helper, engine = office.paths()
        office.verify_engine(engine)
        self.kind = kind
        self.folder = tempfile.TemporaryDirectory(prefix="live-office-")
        root = Path(self.folder.name).resolve()
        self.job = root / "job"
        self.copy_id = secrets.token_hex(16)
        self.names: list[str] = []
        self.parts = 1
        self.total = 0
        try:
            (root / "canary").write_bytes(b"private")
            self.job.mkdir(mode=0o700)
            if saved is None:
                office._source(self.job, kind, text, style)
            else:
                (self.job / ("saved" + office.EXT[kind])).write_bytes(saved)
            with socket.create_server(("127.0.0.1", 0)) as server:
                command = [
                    "/usr/bin/sandbox-exec",
                    "-D",
                    f"PROGRAM={helper}",
                    "-D",
                    f"BIN={helper.parent}",
                    "-D",
                    f"JOB={self.job}",
                    "-D",
                    f"LO={engine}",
                    "-p",
                    office._PROFILE,
                    str(helper),
                    str(engine / "Contents"),
                    self.job.as_uri(),
                    str(server.getsockname()[1]),
                    str(office.KINDS.index(kind)),
                    str(page),
                    "resume-live" if saved else "live",
                ]
                self.proc = subprocess.Popen(  # noqa: S603 - fixed sandbox and pinned engine
                    command,
                    cwd=self.job,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env={
                        "HOME": str(self.job),
                        "TMPDIR": str(self.job) + "/",
                        "XDG_CACHE_HOME": str(self.job),
                        "PATH": "/usr/bin:/bin",
                        "USER": "office",
                        "LANG": "en_US.UTF-8",
                    },
                )
        except Exception:
            self.folder.cleanup()
            raise

    def close(self) -> None:
        if self.proc.stdin:
            with contextlib.suppress(OSError):
                self.proc.stdin.close()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if self.proc.stdout:
            self.proc.stdout.close()
        self.folder.cleanup()

    def send(self, op: str, text: str = "", box: list[int] | None = None, image: bytes = b"") -> dict[str, Any]:
        if op == "addsheet":
            text = text.strip()
            if self.parts >= 30 or text.casefold() in {item.casefold() for item in self.names}:
                raise ValueError
            box = [self.parts+1, 0, 0, 0]
        nums, data = encode(self.kind, op, text, box or [0, 0, 0, 0])
        if op == "image":
            if not image.startswith(b"\x89PNG\r\n\x1a\n") or len(image) > 4194304:
                raise ValueError
            data = image
        if op in ("duplicate", "newslide") and self.parts >= 30 or op == "delete" and self.parts <= 1:
            raise ValueError
        if self.total + len(data) > 24 * 1024 * 1024:
            raise ValueError
        self.total += len(data)
        if op in ("save", "pdf"):
            self.output(op).unlink(missing_ok=True)
        reader, writer = self.proc.stdout, self.proc.stdin
        if reader is None or writer is None:
            raise OSError
        command = "text" if op == "aggregate" else op
        header = " ".join([command, *map(str, nums), str(len(data))]) + "\n"
        watchdog = threading.Timer(48, self.proc.kill)
        watchdog.start()
        try:
            writer.write(header.encode() + data)
            writer.flush()
            line = reader.readline(256).split()
            if op == "selection":
                if len(line) != 2 or line[0] != b"selection" or not 0 <= int(line[1]) <= 16384:
                    raise OSError
                return {"result": "ok", "selection": _state(reader.read(int(line[1])))}
            if len(line) != 19 or line[0] != b"tile":
                raise OSError("helper unavailable")
            values = [int(n) for n in line[1:-2]]
            length = int(line[-1])
            if not 0 <= length <= 32768:
                raise OSError
            state_length = int(line[-2])
            if not 0 <= state_length <= 16384:
                raise OSError
            state = _state(reader.read(state_length))
            if self.kind == "sheets":
                if not 1 <= values[4] <= 30:
                    raise OSError
                self.names = [state.pop("sheet" + str(i), "") for i in range(values[4])]
                if not all(self.names):
                    raise OSError
                if op == "addsheet" and (values[4] != self.parts+1 or self.names[-1] != text):
                    values[0] = 0
            header_data = reader.read(length)
            headers = json.loads(header_data) if header_data else {}
            labels = {}
            for axis in ("rows", "columns"):
                labels[axis] = [
                    [str(item["text"])[:6], item["size"]]
                    for item in headers.get(axis, [])[:100]
                    if isinstance(item.get("size"), int) and str(item.get("text", "")).isalnum()
                ]
            self.parts = values[4]
            height = (1230, 720, 540)[office.KINDS.index(self.kind)]
            pixels = reader.read(960 * height * 4)
            if len(pixels) != 960 * height * 4:
                raise OSError
        finally:
            watchdog.cancel()
        tile = Image.frombytes("RGBA", (960, height), pixels, "raw", "BGRA")
        out = io.BytesIO()
        tile.save(out, "PNG", compress_level=1)
        return {
            "result": "ok" if values[0] else "refused",
            "geometry": values[1:],
            "headers": labels,
            "selection": state,
            "sheets": self.names,
            "png": base64.b64encode(out.getvalue()).decode(),
        }

    def output(self, op: str) -> Path:
        return self.job / ("export" + (".pdf" if op == "pdf" else office.EXT[self.kind]))


def shutdown() -> None:
    with _guard:
        while _sessions:
            _sessions.popitem()[1].close()
        _saved.clear()


class LiveInput(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=office.KINDS)
    operation = serializers.ChoiceField(
        choices=sorted(
            set.union(*map(set, _ALLOWED.values()))
            | {
                "start",
                "close",
                "resume",
                "print",
                "checkpoint",
                "copies",
                "restore",
                "remove",
            }
        )
    )
    document = serializers.RegexField(r"^[0-9a-f]{32}$", required=False)
    text = serializers.CharField(max_length=50000, trim_whitespace=False, allow_blank=True, default="")
    format = serializers.ChoiceField(choices=["plain", "bold", "heading"], default="plain")
    page = serializers.IntegerField(min_value=0, max_value=29, default=0)
    x = serializers.IntegerField(default=0)
    y = serializers.IntegerField(default=0)
    width = serializers.IntegerField(default=0)
    height = serializers.IntegerField(default=0)


def pick(op: str, ext: str) -> Path | None:
    if not document_views.dialog_lock.acquire(blocking=False):
        raise ValueError
    try:
        if op == "image":
            picker = document_views.image_picker()
            chosen = picker() if picker else None
            return validate_document_path(chosen, IMAGE_SUFFIXES) if chosen else None
        dialog = document_views.signed_picker() if op == "resume" else document_views.save_picker()
        path = dialog(ext) if dialog else None
        if not path:
            return None
        return validate_document_path(path, (ext,)) if op == "resume" else validate_output_path(path, ext)
    finally:
        document_views.dialog_lock.release()


def dispatch(data: dict[str, Any]) -> dict[str, Any]:
    kind, op = data["kind"], data["operation"]
    key = data.get("document", "")
    ext = ".pdf" if op == "pdf" else office.EXT[kind]
    if op in ("copies", "remove"):
        store = checkpoints.Store(Path(settings.IOAI_DATA_DIR))
        if op == "copies":
            return store.list_copies()
        store.read(kind, key)
        store.path(kind, key).unlink()
        return {"result": "removed"}
    if op in ("start", "resume", "restore"):
        if len(_sessions) >= 3 or psutil.virtual_memory().available < 512 * 1024**2:
            return {"result": "full"}
        saved = None
        if op == "resume":
            source = pick(op, ext)
            if not source:
                return {"result": "cancelled"}
            # Require either an in-memory export or a matching authenticated local receipt.
            selected = office.read(source)
            saved = _saved.get((kind, hashlib.sha256(selected).digest()))
            if saved is None:
                try:
                    checkpoints.Store(Path(settings.IOAI_DATA_DIR)).receipt(kind, selected, issue=False)
                except (OSError, ValueError):
                    return {"result": "unknown"}
                saved = selected
        if op == "restore":
            saved = checkpoints.Store(Path(settings.IOAI_DATA_DIR)).read(kind, key)
        if saved is not None:
            checkpoints.validate(kind, saved)
        session = Session(kind, data["text"], data["page"], data["format"], saved)
        try:
            reply = session.send("view")
        except Exception:
            session.close()
            raise
        key = secrets.token_hex(16)
        _sessions[key] = session
        return {**reply, "document": key}
    if key not in _sessions or _sessions[key].kind != kind:
        return {"result": "closed"}
    session = _sessions[key]
    if op == "close":
        _sessions.pop(key).close()
        return {"result": "closed"}
    if op == "print":
        if print_pdf is None or session.send("pdf")["result"] != "ok":
            return {"result": "refused"}
        payload = office.read(session.output("pdf"))
        if not payload.startswith(b"%PDF-") or not print_pdf(payload):
            return {"result": "refused"}
        return {"result": "ok"}
    if op == "checkpoint":
        if session.send("save")["result"] != "ok":
            return {"result": "refused"}
        payload = office.read(session.output("save"))
        try:
            checkpoints.Store(Path(settings.IOAI_DATA_DIR)).write(kind, session.copy_id, payload)
        except checkpoints.RecoveryFull:
            return {"result": "recovery_full"}
        return {"result": "ok"}
    image = b""
    target = None
    if op in ("save", "pdf", "image"):
        target = pick(op, ext)
        if not target:
            return {"result": "cancelled"}
        if op == "image":
            service = ocr_views.current_ocr_service()
            if not service or not service.enabled:
                return {"result": "refused"}
            image = base64.b64decode(service.look(target, 1)["png"], validate=True)
    nums = [data[field] for field in ("x", "y", "width", "height")]
    reply = session.send(op, data["text"], nums, image)
    if op in ("save", "pdf") and target and reply["result"] == "ok":
        payload = office.read(session.output(op))
        with atomic_output(target) as file:
            file.write_bytes(payload)
        if op == "save":
            try:
                checkpoints.Store(Path(settings.IOAI_DATA_DIR)).receipt(kind, payload, issue=True)
            except (OSError, ValueError):
                reply["temporary"] = True
            _saved[kind, hashlib.sha256(payload).digest()] = payload
            while len(_saved) > 6:
                _saved.popitem(last=False)
        record_export(target)
        reply["name"] = target.name
    return reply


class LiveOffice(GenericAPIView):
    serializer_class = LiveInput

    def post(self, request: Request) -> Response:
        form = LiveInput(data=request.data)
        if not form.is_valid():
            return error_response(request._request, 400)
        refused = editions.refusal(request, "office")
        if refused is not None:
            return refused
        if not office.available():
            return Response({"result": "unavailable"})
        with _guard:
            try:
                return Response(dispatch(form.validated_data))
            except (AccessError, ValueError, FileExistsError, JobFailed):
                return Response({"result": "refused"})
            except (OSError, subprocess.SubprocessError):
                return Response({"result": "failed"})
