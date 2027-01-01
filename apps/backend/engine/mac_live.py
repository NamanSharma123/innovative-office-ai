"""Bounded LibreOfficeKit sessions for local drafts. No public path, raw UNO or document upload."""

from __future__ import annotations

import base64
import contextlib
import csv
import gc
import hashlib
import html
import io
import json
import logging
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
from django.conf import settings
from django.db import DatabaseError
from PIL import Image
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import app_settings, document_views, editions
from core.atomic import atomic_output
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.errors import error_response
from core.logging_config import log_event
from engine import mac_checkpoints as checkpoints
from engine import mac_documents as office
from engine import mac_rewrite as rewrite
from engine import mac_sheets, mac_slides, ocr_views, office_templates, pdf_views
from engine import mac_templates as templates
from engine import mac_tools as tools
from engine.pdf import IMAGE_SUFFIXES
from engine.text_documents import clean
from jobs.models import RecentFile
from jobs.recent import entry_id, record_export, record_opened, relocate
from jobs.registry import JobFailed

_COMMON = frozenset(
    [
        "view",
        "sharp",
        "selection",
        "ink",
        "rectangle",
        "ellipse",
        "arrow",
        "star",
        "line",
        "shapefill",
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
            "highlight",
            "upper",
            "lower",
            "titlecase",
            "onehalf",
            "paragraphmore",
            "paragraphless",
            "columns",
            "header",
            "footer",
            "toheader",
            "tofooter",
            "pagenumber",
            "pagecount",
            "footnote",
            "endnote",
            "comment",
            "track",
            "accept",
            "reject",
            "marks",
            "watermark",
            "margins",
            "merge",
            "addrow",
            "addcolumn",
            "rowabove",
            "columnleft",
            "deleterow",
            "deletecolumn",
            "deletetable",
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
            "color",
            "fill",
            "borders",
            "thousands",
            "general",
            "freeze",
            "clearcells",
            "fitcolumns",
            "top",
            "middle",
            "bottom",
            "rowabove",
            "columnleft",
            "deleterow",
            "deletecolumn",
            "renamesheet",
            "removesheet",
            "copysheet",
            "sheetpage",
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
            "color",
            "find",
            "transition",
            "animate",
            "effects",
            "textbox",
            "table",
            "objectleft",
            "objectcenter",
            "objectright",
            "group",
            "ungroup",
            "slidesize",
        ]
    ),
}
# "mark" and the like are steps of a larger tool: the engine gets them, a request cannot ask for them.
_ENGINE = {kind: _ALLOWED[kind] | tools.COMMANDS[kind] | tools.INTERNAL[kind] | {"export"} for kind in _ALLOWED}
OTHERS = {"writer": (".odt", ".rtf", ".txt"), "sheets": (".ods", ".csv"), "slides": (".odp",)}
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
# The view sends an index, never a colour value. The last entry removes a fill or highlight.
_COLOURS = (0, 0x2048B0, 0xAD2525, 0x187954, 0x7437A1, 0xB55508, 0xFFFFFF, 0xFFF200, 0xD9D9D9, 0xBFD7F5, 0xC6E7C8,
            0xF8CBAD, -1)
INK_WIDTHS = (35, 90, 210)  # hundredths of a millimetre
_FILLS = {"highlight": "CharBackColor", "fill": "BackgroundColor", "shapefill": "FillColor"}
_SHEET_NAME = re.compile(r"[a-zA-Z0-9_ \u0900-\u097f-]{1,31}")
_PAPER = ((21000, 29700), (21590, 27940), (14800, 21000))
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
MEDIA_SUFFIXES = (*mac_slides.VIDEO, *mac_slides.AUDIO)
guard = threading.Lock()
print_pdf: Callable[[bytes], bool] | None = None
toggle_fullscreen: Callable[[], None] | None = None
_sessions: dict[str, Session] = {}
_saved: OrderedDict[tuple[str, bytes], bytes] = OrderedDict()


def _ink(text: str) -> str:
    """Freehand strokes "x y x y;x y x y" in document units. Bounded, digits only."""
    strokes = text.split(";")
    if len(text) > 30000 or not 1 <= len(strokes) <= 60:
        raise ValueError
    for stroke in strokes:
        numbers = stroke.split(" ")
        if not 4 <= len(numbers) <= 1000 or len(numbers) % 2 or not all(
            re.fullmatch("[0-9]{1,5}", number) and int(number) <= 50000 for number in numbers
        ):
            raise ValueError
    return text


def _borders(style: int) -> dict[str, Any]:
    """Borders of the chosen cells: 0 none, 1 every line, 2 the outside only."""

    def line(width: int) -> dict[str, Any]:
        names = {"InnerLineWidth": 0, "OuterLineWidth": width, "LineDistance": 0, "LineStyle": 0}
        value: dict[str, Any] = {name: {"type": "short", "value": number} for name, number in names.items()}
        value["Color"] = {"type": "com.sun.star.util.Color", "value": 0}
        value["LineWidth"] = {"type": "unsigned long", "value": width}
        return {"type": "com.sun.star.table.BorderLine2", "value": value}

    outer, inner = line(18 if style else 0), line(18 if style == 1 else 0)
    distance = {"type": "long", "value": 0}
    valid = {"type": "short", "value": 15 if style == 2 else 127}
    return {
        "OuterBorder": {"type": "[]any", "value": [outer, outer, outer, outer, distance]},
        "InnerBorder": {"type": "[]any", "value": [inner, inner, {"type": "short", "value": 0}, valid, distance]},
    }


def encode(kind: str, op: str, text: str, box: list[int]) -> tuple[list[int], bytes]:
    """Translate a small set of typed operations. Never pass user-supplied dispatch JSON."""
    if op not in _ENGINE[kind] or len(box) != 4 or any(type(n) is not int or not 0 <= n <= 50000 for n in box):
        raise ValueError
    a, b, c, _ = box
    if op in tools.COMMANDS[kind] or op in tools.INTERNAL[kind]:
        try:
            return tools.arguments(op, text, box, _COLOURS)
        except IndexError as error:
            raise ValueError from error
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
    if op == "ink":
        if not 0 <= a < len(_COLOURS) - 1 or not 0 <= b < len(INK_WIDTHS):
            raise ValueError
        return [_COLOURS[a], INK_WIDTHS[b], 0, 0], _ink(text).encode()
    if op == "text":
        if not text or len(text) > 8192 or clean(text) != text:
            raise ValueError
        if kind == "sheets" and any(
            cell.lstrip().startswith(("=", "+", "@")) for row in text.splitlines() for cell in row.split("\t")
        ):
            raise ValueError
        return box, text.encode()
    if op in ("addsheet", "renamesheet"):
        if not 1 <= a <= 30 or not _SHEET_NAME.fullmatch(text) or not text.strip():
            raise ValueError
        args = {"Name": {"type": "string", "value": text}, "Index": {"type": "long", "value": a}}
    elif op == "removesheet":
        if not 1 <= a <= 30:
            raise ValueError
        args = {"Index": {"type": "unsigned short", "value": a}}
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
        if (a, b) not in _PAPER and (b, a) not in _PAPER:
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
        if a >= len(_COLOURS) - 1:
            raise ValueError
        args["Color"] = {"type": "long", "value": _COLOURS[a]}
    elif op in _FILLS:
        if a >= len(_COLOURS) or (op == "shapefill" and _COLOURS[a] < 0):
            raise ValueError
        args[_FILLS[op]] = {"type": "long", "value": _COLOURS[a]}
    elif op == "borders":
        if a > 2:
            raise ValueError
        args = _borders(a)
    elif op == "columns":
        if not 1 <= a <= 3:
            raise ValueError
        args["PageColumnType"] = {"type": "unsigned short", "value": a}
    elif op in ("header", "footer"):
        args["On"] = {"type": "boolean", "value": True}
    elif op == "track":
        if a > 1:
            raise ValueError
        args["TrackChanges"] = {"type": "boolean", "value": bool(a)}
    elif op == "comment":
        if not text.strip() or len(text) > 500 or clean(text) != text:
            raise ValueError
        args["Text"] = {"type": "string", "value": text}
    elif op == "watermark":
        if not text.strip() or not re.fullmatch(r"[a-zA-Z0-9 \u0900-\u097f-]{1,30}", text):
            raise ValueError
        args = {
            "Text": {"type": "string", "value": text},
            "Font": {"type": "string", "value": "Liberation Sans"},
            "Angle": {"type": "short", "value": 45},
            "Transparency": {"type": "short", "value": 50},
            "Color": {"type": "long", "value": 0xC0C0C0},
        }
    elif op == "slidesize":
        if (a, b) not in ((28000, 15750), (25400, 19050)):
            raise ValueError
        args = {
            "AttributePageSize.Width": {"type": "long", "value": a},
            "AttributePageSize.Height": {"type": "long", "value": b},
        }
    elif op == "table":
        if not 1 <= a <= 12 or not 1 <= b <= 20:
            raise ValueError
        args = {"Columns": {"type": "long", "value": a}, "Rows": {"type": "long", "value": b}}
    elif op == "layout":
        if a not in (0, 1, 3, 19, 20):
            raise ValueError
        args["WhatLayout"] = {"type": "long", "value": a}
    return box, json.dumps(args).encode() if args else b""


def _table(text: str) -> bytes:
    """Rows and tabs as a table for the engine. Nothing the user pasted is read as markup."""
    cell = '<td><font face="Arial">{}</font></td>'
    rows = ("".join(cell.format(html.escape(value)) for value in row.split("\t")) for row in text.splitlines())
    head = '<html><head><meta charset="utf-8"></head><body><table>'
    return (head + "".join(f"<tr>{row}</tr>" for row in rows) + "</table></body></html>").encode()


def _state(data: bytes) -> dict[str, str]:
    fields = data.decode().split("\0")
    if len(fields) % 2 != 1 or fields[-1] or len(fields) > 129:
        raise OSError
    return dict(zip(fields[:-1:2], fields[1::2], strict=True))


# What leaves the document as it was. Everything else counts as a change that is not saved yet.
_NO_CHANGE = frozenset(
    {"view", "sharp", "selection", "save", "pdf", "copy", "sheet", "find", "click", "part", "all", "marks",
     "export"}) | tools.NO_CHANGE
_MOVES = frozenset(_KEYS) - {"Enter", "Tab", "Backspace", "Delete"}


def unsaved() -> int:
    """How many open documents hold changes that are in no file yet. Asked before the window closes."""
    return sum(session.dirty for session in list(_sessions.values()))


class Session:
    def __init__(
        self, kind: str, text: str, page: int, style: str, saved: bytes | None = None, template: str = "",
        ending: str = "",
    ):
        office.validate(kind, text if text.strip() else "x" + text, page, style)
        helper, engine = office.paths()
        office.ensure_engine(engine)
        self.kind = kind
        self.title = "saved" if saved is not None else "input"
        # Protected worksheets and rules for cells. None: not known yet, the next edit asks for them.
        self.guards: mac_sheets.Guards | None = None if saved is not None or template else (set(), [])
        self.folder = tempfile.TemporaryDirectory(prefix="live-office-")
        root = Path(self.folder.name).resolve()
        self.job = root / "job"
        self.copy_id = secrets.token_hex(16)
        self.names: list[str] = []
        self.parts = 1
        self.geometry: list[int] = []
        self.total = 0
        # A restored copy, or text that came with the start, is in no file yet.
        self.dirty = bool(text.strip())
        self.file: tuple[Path, bytes] | None = None  # where it was last saved, and the fingerprint of what was written
        self.ranges: list[str] = []
        self.sections: list[str] = mac_slides.read_sections(saved) if saved and kind == "slides" and not ending else []
        self.place = {"address": "A1"}
        try:
            (root / "canary").write_bytes(b"private")
            self.job.mkdir(mode=0o700)
            if template:
                office_templates.write(self.job, kind, template)
            elif saved is None:
                office._source(self.job, kind, text, style)
            else:
                (self.job / ("saved" + (ending or office.EXT[kind]))).write_bytes(saved)
            with socket.create_server(("127.0.0.1", 0)) as server:
                self.proc = office.start(
                    helper, engine, self.job, server.getsockname()[1], office.KINDS.index(kind), page,
                    {"": "resume-live", ".rtf": "resume-rtf"}.get(ending, "resume-open") if saved else "live",
                )
        except Exception:
            office.discard(self.folder)
            raise

    @property
    def part(self) -> int:
        """The slide or worksheet in view."""
        return self.geometry[4] if len(self.geometry) > 4 else 0

    def chosen(self) -> str:
        """The chosen cells, as "B2" or "B2:D9"."""
        return tools.address(self.place["address"])

    def object(self) -> list[int]:
        """Where the selected object stands."""
        box = self.geometry[10:14]
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
            raise ValueError
        return box

    def fit_sections(self) -> None:
        self.sections = (self.sections + [""] * self.parts)[:self.parts]

    def _keep_sections(self, op: str, before: int) -> None:
        """The names of the sections stay with their slides when slides are added, moved or removed."""
        if op in ("newslide", "duplicate") and self.parts == len(self.sections) + 1:
            self.sections.insert(before + 1, "")
        elif op == "delete" and self.parts == len(self.sections) - 1:
            name = self.sections.pop(before)
            if name and before < len(self.sections):
                self.sections[before] = self.sections[before] or name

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
        office.discard(self.folder)
        gc.collect()  # what templates and rewrites of the file left behind

    def send(self, op: str, text: str = "", box: list[int] | None = None, image: bytes = b"") -> dict[str, Any]:
        if op == "addsheet":
            text = text.strip()
            if self.parts >= 30 or text.casefold() in {item.casefold() for item in self.names}:
                raise ValueError
            box = [self.parts+1, 0, 0, 0]
        if op == "renamesheet":
            text = text.strip()
            index = (box or [0])[0]
            if index > self.parts or text.casefold() in {
                item.casefold() for number, item in enumerate(self.names, 1) if number != index
            }:
                raise ValueError
        if op == "removesheet" and (self.parts <= 1 or (box or [0])[0] > self.parts):
            raise ValueError
        if op == "copysheet" and self.parts >= 30:
            raise ValueError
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
        before = self.part
        if self.kind == "slides" and self.geometry:
            self.fit_sections()
        reader, writer = self.proc.stdout, self.proc.stdin
        if reader is None or writer is None:
            raise OSError
        command = "text" if op == "aggregate" else op
        if self.kind == "sheets" and op == "text" and "\n" in text:
            command, data = "cells", _table(text)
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
            scale = 2 if op == "sharp" else 1
            width, height = 960 * scale, (1230, 720, 540)[office.KINDS.index(self.kind)] * scale
            pixels = reader.read(width * height * 4)
            if len(pixels) != width * height * 4:
                raise OSError
        finally:
            watchdog.cancel()
        tile = Image.frombytes("RGBA", (width, height), pixels, "raw", "BGRA")
        out = io.BytesIO()
        tile.save(out, "PNG", compress_level=1)
        result = "ok" if values[0] else "refused"
        self.geometry = values[1:]
        if state.get("address"):
            self.place["address"] = state["address"]
        if self.kind == "slides":
            self._keep_sections(op, before)
        if result == "ok" and op not in _NO_CHANGE and not (op == "key" and text in _MOVES):
            self.dirty = True
        return {
            "result": result,
            "geometry": values[1:],
            "headers": labels,
            "selection": state,
            "sheets": self.names,
            "png": base64.b64encode(out.getvalue()).decode(),
        }

    def output(self, op: str) -> Path:
        """The finished file. `op` is "save", "pdf", or the ending of another format."""
        return self.job / ("export" + (op if op.startswith(".") else ".pdf" if op == "pdf" else office.EXT[self.kind]))


def shutdown() -> None:
    """Ends every engine and removes its folder. A document that cannot be removed does not keep the others open."""
    with guard:
        while _sessions:
            try:
                _sessions.popitem()[1].close()
            except OSError:
                logging.getLogger("ioai.editor").warning("editor_folder_kept")
        _saved.clear()


class LiveInput(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=office.KINDS)
    operation = serializers.ChoiceField(
        choices=sorted(
            set.union(*map(set, _ALLOWED.values()), *tools.COMMANDS.values(), *tools.TOOLS.values())
            | {
                "savesame",
                "savecopy",
                "renamefile",
                "export",
                "preview",
                "media",
                "fullscreen",
                "start",
                "close",
                "resume",
                "print",
                "checkpoint",
                "copies",
                "restore",
                "remove",
                "convert",
                "savetemplate",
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
    # "resume" only: an entry of the recent list instead of the dialog. The same receipt check applies.
    # "restore" only: an earlier version of that copy, by the time it was saved.
    version = serializers.IntegerField(required=False, min_value=1, max_value=10**14 - 1)
    # "start" only: a template that ships with the application, or one the user saved.
    template = serializers.RegexField(r"^(?:[a-z][a-z-]{1,40}|[0-9a-f]{32})$", required=False)
    recent = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)


def listed(recent_id: int, ext: str) -> Path:
    entry = RecentFile.objects.filter(pk=recent_id).first()
    if entry is None:
        raise ValueError
    return validate_document_path(str(entry.path), (ext,))


def pick(op: str, ext: str, name: str = "") -> Path | None:
    if not document_views.dialog_lock.acquire(blocking=False):
        raise ValueError
    try:
        if op in ("image", "media"):
            suffixes = IMAGE_SUFFIXES if op == "image" else MEDIA_SUFFIXES
            picker = document_views.image_picker() if op == "image" else document_views.media_picker()
            chosen = picker() if picker else None
            return validate_document_path(chosen, suffixes) if chosen else None
        dialog = document_views.signed_picker() if op == "resume" else document_views.save_picker()
        # The proposed name is only text for the dialog; the user chooses the file, and the choice is checked below.
        named = re.fullmatch(r"[^/\\:\0-\x1f.][^/\\:\0-\x1f]{0,99}", name) is not None and op != "resume"
        path = (dialog(ext, name) if named else dialog(ext)) if dialog else None
        if not path:
            return None
        return validate_document_path(path, (ext,)) if op == "resume" else validate_output_path(path, ext, (ext,))
    finally:
        document_views.dialog_lock.release()


def _digest(payload: bytes) -> bytes:
    return hashlib.sha256(payload).digest()


def own_file(kind: str, source: Path) -> bytes | None:
    """The file's bytes if this Mac's editor saved exactly them: an export of this run or an authenticated receipt."""
    selected = office.read(source)
    saved = _saved.get((kind, hashlib.sha256(selected).digest()))
    if saved is not None:
        return saved
    try:
        checkpoints.Store(Path(settings.IOAI_DATA_DIR)).receipt(kind, selected, issue=False)
    except (OSError, ValueError):
        return None
    return selected


def first_page(kind: str, saved: bytes) -> bytes:
    """A picture of an accepted document's first page."""
    session = Session(kind, "", 0, "plain", saved)
    try:
        return base64.b64decode(session.send("view")["png"])
    finally:
        session.close()


def convert(kind: str) -> dict[str, Any]:
    """A file this Mac's editor saved, as a PDF. Files from elsewhere are refused, as they are for opening."""
    source = pick("resume", office.EXT[kind])
    if source is None:
        return {"result": "cancelled"}
    saved = own_file(kind, source)
    if saved is None:
        return {"result": "unknown"}
    checkpoints.validate(kind, saved)
    target = pick("pdf", ".pdf")
    if target is None:
        return {"result": "cancelled"}
    session = Session(kind, "", 0, "plain", saved)
    try:
        if session.send("view")["result"] != "ok" or session.send("pdf")["result"] != "ok":
            return {"result": "failed"}
        payload = office.read(session.output("pdf"))
    finally:
        session.close()
    if not payload.startswith(b"%PDF-"):
        return {"result": "failed"}
    with atomic_output(target) as file:
        file.write_bytes(payload)
    record_export(target)
    return {"result": "ok", "name": target.name}


_REWRITES = frozenset({"margins", "sheetpage", "transition", "animate"})


def _export(session: Session) -> bytes:
    if session.send("save")["result"] != "ok":
        raise OSError("export failed")
    payload = office.read(session.output("save"))
    return mac_slides.write_sections(payload, session.sections) if session.kind == "slides" else payload


def rebuild(key: str, change: Callable[[bytes], bytes]) -> dict[str, Any]:
    """For settings the engine has no command for: its own export is edited and opened again in its place.

    The old session stays until the new one has shown the document, so a failure loses nothing. Undo starts afresh.
    """
    old = _sessions[key]
    part = old.part if old.kind != "writer" else 0
    page = old.geometry[2] // max(old.geometry[1], 1) if old.kind == "writer" and old.geometry else 0
    fresh = Session(old.kind, "", 0, "plain", change(_export(old)))
    try:
        reply = fresh.send("view")
        if part:
            reply = fresh.send("sheet" if old.kind == "sheets" else "part", box=[part, 0, 0, 0])
        elif page:
            reply = fresh.send("part", box=[min(page, 99), 0, 0, 0])
        if old.kind == "sheets" and old.place["address"] != "A1":
            reply = fresh.send("goto", old.chosen())
        if reply["result"] != "ok":
            raise OSError("reopen failed")
    except Exception:
        fresh.close()
        raise
    fresh.copy_id, fresh.dirty, fresh.file, fresh.ranges = old.copy_id, True, old.file, old.ranges
    fresh.sections = old.sections
    _sessions[key] = fresh
    old.close()
    return {**reply, "rebuilt": True}


def merge(session: Session, text: str) -> dict[str, Any]:
    """One letter for each row of the typed list, in one PDF. The open document itself is not changed."""
    fields, people = rewrite.recipients(text)
    letter = _export(session)
    original = rewrite.writer_text(letter)
    used = [field for field in fields if f"\u00ab{field}\u00bb" in original]
    if not used:
        return {"result": "no_fields"}
    target = pick("pdf", ".pdf")
    if target is None:
        return {"result": "cancelled"}
    pages = []
    copy = Session("writer", "", 0, "plain", letter)
    try:
        if copy.send("view")["result"] != "ok":
            return {"result": "failed"}
        for person in people:
            for field in used:
                copy.send("replace", f"\u00ab{field}\u00bb\n{person[field]}")
            if copy.send("pdf")["result"] != "ok":
                return {"result": "failed"}
            pages.append(office.read(copy.output("pdf")))
            for _ in used:
                copy.send("undo")
            # A letter must never carry the previous person's details: go on only from the untouched text.
            if rewrite.writer_text(_export(copy)) != original:
                return {"result": "failed"}
    finally:
        copy.close()
    payload = rewrite.join_pdfs(pages)
    with atomic_output(target) as file:
        file.write_bytes(payload)
    record_export(target)
    return {"result": "ok", "name": target.name, "letters": len(pages), "recent": entry_id(target)}


def _keep(kind: str, payload: bytes, reply: dict[str, Any]) -> None:
    """Remembers the fingerprint of a file just written, so that this Mac's editor opens it again later."""
    try:
        checkpoints.Store(Path(settings.IOAI_DATA_DIR)).receipt(kind, payload, issue=True)
    except (OSError, ValueError):
        reply["temporary"] = True
    _saved[kind, _digest(payload)] = payload
    while len(_saved) > 6:
        _saved.popitem(last=False)


def _unchanged(session: Session) -> Path | None:
    """The file of this document, if it is still exactly what was written there."""
    if session.file is None:
        return None
    path, digest = session.file
    try:
        path = validate_document_path(str(path), (office.EXT[session.kind],))
        return path if _digest(office.read(path)) == digest else None
    except (AccessError, OSError, ValueError):
        return None


def save_same(session: Session) -> dict[str, Any]:
    """Writes to the file chosen before. Someone else's change to that file is never overwritten."""
    if session.file is None:
        return {"result": "no_file"}
    target = _unchanged(session)
    if target is None:
        return {"result": "changed_outside"}
    payload = _export(session)
    with atomic_output(target, overwrite=True) as file:
        file.write_bytes(payload)
    session.file, session.dirty = (target, _digest(payload)), False
    reply: dict[str, Any] = {"result": "ok", "name": target.name, "recent": entry_id(target)}
    _keep(session.kind, payload, reply)
    return reply


def rename_file(session: Session, name: str) -> dict[str, Any]:
    """Another name in the same folder. An existing file is never replaced."""
    old = _unchanged(session)
    if old is None:
        return {"result": "no_file" if session.file is None else "changed_outside"}
    ext = office.EXT[session.kind]
    name = name.strip()
    name = name[:-len(ext)] if name.lower().endswith(ext) else name
    if not re.fullmatch(r"[^/\\:\0-\x1f.][^/\\:\0-\x1f]{0,99}", name):
        raise ValueError
    try:
        new = validate_output_path(str(old.with_name(name + ext)), ext)
    except AccessError as error:
        if error.code == "target_exists":
            return {"result": "name_taken"}
        raise
    new.hardlink_to(old)
    old.unlink()
    listed_as = entry_id(old)
    if listed_as is not None:
        relocate(listed_as, new)
    session.file = (new, session.file[1]) if session.file else None
    return {"result": "ok", "name": new.name, "recent": listed_as}


def export_as(session: Session, choice: int, name: str) -> dict[str, Any]:
    """The document in another format. The open document stays the DOCX, XLSX or PPTX it was."""
    if not 0 <= choice < len(OTHERS[session.kind]):
        raise ValueError
    ext = OTHERS[session.kind][choice]
    target = pick("export", ext, name.strip())
    if target is None:
        return {"result": "cancelled"}
    session.output(ext).unlink(missing_ok=True)
    if session.send("export", box=[choice, 0, 0, 0])["result"] != "ok":
        return {"result": "failed"}
    payload = office.read(session.output(ext))
    with atomic_output(target) as file:
        file.write_bytes(payload)
    record_export(target)
    reply: dict[str, Any] = {"result": "ok", "name": target.name, "recent": entry_id(target)}
    _keep(session.kind, payload, reply)
    return reply


def preview(session: Session, page: int) -> dict[str, Any]:
    """A page of the PDF that printing would use, drawn by the restricted PDF worker."""
    service = pdf_views.current_pdf_service()
    if service is None or not service.enabled or session.send("pdf")["result"] != "ok":
        return {"result": "refused"}
    source = session.output("pdf")
    pages = int(service.look(source)["pages"])
    page = min(max(page, 0), pages - 1)
    return {"result": "ok", "pages": pages, "page": page, "png": service.look(source, page + 1)["png"]}


def _plain(kind: str, ext: str, payload: bytes) -> str:
    """The text of an own TXT or CSV file, as the text a new document starts with."""
    text = payload.decode("utf-8-sig").replace("\r\n", "\n")
    if ext == ".csv":
        rows = list(csv.reader(io.StringIO(text)))
        cells = [cell for row in rows for cell in row]
        if any("\t" in cell or "\n" in cell or cell.lstrip().startswith(("=", "+", "@")) for cell in cells):
            raise ValueError
        text = "\n".join("\t".join(row) for row in rows)
    return text.rstrip("\n")


def begin(kind: str, *source: Any) -> tuple[Session, dict[str, Any]]:
    """Opens a document and draws it. An engine that ends before its first picture is started once more: nothing was
    typed yet, so nothing can be lost or done twice. Every start checks the walls anew."""
    for attempt in (1, 2):
        session = None
        try:
            session = Session(kind, *source)
            return session, session.send("view")
        except Exception as error:
            code = None
            if session is not None:
                if isinstance(error, OSError):
                    time.sleep(0.2)  # its output closes a moment before its exit code can be read
                    code = session.proc.poll()
                session.close()
            if not isinstance(error, OSError):
                raise
            log_event(logging.getLogger("ioai.engine"), "editor_start_failed", logging.WARNING, kind=kind,
                      attempt=attempt, error_code="still_running" if code is None else f"exit_{code & 0xFFFFFFFF}")
            if attempt == 2:
                raise
    raise AssertionError


def dispatch(data: dict[str, Any]) -> dict[str, Any]:
    kind, op = data["kind"], data["operation"]
    key = data.get("document", "")
    ext = ".pdf" if op == "pdf" else office.EXT[kind]
    if op == "fullscreen":
        if toggle_fullscreen is None:
            return {"result": "refused"}
        toggle_fullscreen()
        return {"result": "ok"}
    if op in ("copies", "remove"):
        store = checkpoints.Store(Path(settings.IOAI_DATA_DIR))
        if op == "copies":
            store.expire(app_settings.load(Path(settings.IOAI_DATA_DIR)).recovery_days,
                         {session.copy_id for session in _sessions.values()})
            return store.list_copies()
        store.remove(kind, key)
        return {"result": "removed"}
    if op in ("start", "resume", "restore", "convert"):
        if len(_sessions) >= 3 or psutil.virtual_memory().available < 512 * 1024**2:
            return {"result": "full"}
        if op == "convert":
            return convert(kind)
        saved = source = None
        text, ending = data["text"], ""
        if op == "resume":
            if data["text"]:
                ending = data["text"]
                if ending not in OTHERS[kind] or "recent" in data:
                    raise ValueError
                ext, text = ending, ""
            source = listed(data["recent"], ext) if "recent" in data else pick(op, ext)
            if not source:
                return {"result": "cancelled"}
            saved = own_file(kind, source)
            if saved is None:
                return {"result": "unknown"}
            if ending in (".txt", ".csv"):
                saved, text, ending = None, _plain(kind, ending, saved), ""
        if op == "restore":
            store = checkpoints.Store(Path(settings.IOAI_DATA_DIR))
            saved = store.read_version(kind, key, data["version"]) if "version" in data else store.read(kind, key)
        template = data.get("template", "") if op == "start" else ""
        if re.fullmatch("[0-9a-f]{32}", template):
            saved, template = templates.Store(Path(settings.IOAI_DATA_DIR)).read(kind, template)[1], ""
        # Other formats are opened only with a receipt: they are byte for byte what this Mac's engine wrote.
        if saved is not None and not ending:
            checkpoints.validate(kind, saved)
        session, reply = begin(kind, text, data["page"], data["format"], saved, template, ending)
        key = secrets.token_hex(16)
        session.dirty = session.dirty or op == "restore"
        _sessions[key] = session
        if source is not None:
            if source.suffix.lower() == office.EXT[kind] and saved is not None:
                session.file = (source, _digest(saved))
            session.dirty = False
            try:
                record_opened(source)
            except DatabaseError:
                logging.getLogger("ioai.recent").warning("recent_open_not_recorded")
            reply["name"] = source.name
        return {**reply, "document": key}
    if key not in _sessions or _sessions[key].kind != kind:
        return {"result": "closed"}
    session = _sessions[key]
    if op in tools.INTERNAL[kind]:  # "top" is also the name of a command of Sheets
        raise ValueError
    if op == "close":
        _sessions.pop(key).close()
        return {"result": "closed"}
    if op == "savetemplate":
        shown = session.send("view" if kind == "writer" else "part")
        uid = templates.Store(Path(settings.IOAI_DATA_DIR)).add(
            kind, data["text"], _export(session), base64.b64decode(shown["png"]))
        return {"result": "ok", "template": uid}
    if op == "all" and kind == "slides" and session.send("selection")["selection"].get("context") == "DrawLine":
        session.send("key", "Escape")  # a line that was just drawn keeps the selection to itself
    if op == "merge" and kind == "writer":  # in Sheets the same name merges cells
        return merge(session, data["text"])
    if op == "effects":
        return {"result": "ok", "effects": tools.effects(session, _export(session))}
    if op == "savesame":
        return save_same(session)
    if op == "renamefile":
        return rename_file(session, data["text"])
    if op == "export":
        return export_as(session, data["x"], data["text"])
    if op == "preview":
        return preview(session, data["x"])
    if op == "media":
        source = pick("media", "")
        if source is None:
            return {"result": "cancelled"}
        content, slide = office.read(source, mac_slides.MEDIA_LIMIT), session.part
        return rebuild(key, lambda file: mac_slides.add_media(file, slide, source.name, content))
    if op in tools.TOOLS[kind]:
        try:
            reply = tools.run(session, op, data, _COLOURS, _export, lambda change: rebuild(key, change))
            # The engine fills in a new table of contents when it is asked to.
            return {**_sessions[key].send("updateindex"), "rebuilt": True} if reply["result"] == "contents" else reply
        except (IndexError, KeyError) as error:
            raise ValueError from error
    if op in _REWRITES or (op == "ink" and kind == "slides"):
        if op not in _ALLOWED[kind]:
            raise ValueError
        part = session.geometry[4] if len(session.geometry) > 4 else 0
        a, b = data["x"], data["y"]
        if op == "ink":
            (colour, width, *_), strokes = encode(kind, op, data["text"], [a, b, 0, 0])
            return rebuild(key, lambda file: rewrite.draw(file, part, strokes.decode(), colour, width))
        change = {
            "margins": lambda file: rewrite.margins(file, a),
            "sheetpage": lambda file: rewrite.sheet_page(file, part, a, b),
            "transition": lambda file: rewrite.transition(file, None if b else part, a),
            "animate": lambda file: rewrite.animate(file, part, a),
        }[op]
        return rebuild(key, change)
    if op == "print":
        if print_pdf is None or session.send("pdf")["result"] != "ok":
            return {"result": "refused"}
        payload = office.read(session.output("pdf"))
        if not payload.startswith(b"%PDF-") or not print_pdf(payload):
            return {"result": "refused"}
        return {"result": "ok"}
    if op == "checkpoint":
        payload = _export(session)
        try:
            checkpoints.Store(Path(settings.IOAI_DATA_DIR)).write(kind, session.copy_id, payload)
        except checkpoints.RecoveryFull:
            return {"result": "recovery_full"}
        return {"result": "ok"}
    image = b""
    target = None
    copy, op = op == "savecopy", "save" if op == "savecopy" else op
    if op in ("save", "pdf", "image"):
        target = pick(op, ext, data["text"].strip() if op != "image" else "")
        if not target:
            return {"result": "cancelled"}
        if op == "image":
            service = ocr_views.current_ocr_service()
            if not service or not service.enabled:
                return {"result": "refused"}
            image = base64.b64decode(service.look(target, 1)["png"], validate=True)
    nums = [data[field] for field in ("x", "y", "width", "height")]
    text = "" if op in ("save", "pdf") else data["text"]
    if op in tools.COMMANDS[kind]:
        text = tools.prepare(session, op, text, _export)
    if kind == "sheets":
        free = op in _NO_CHANGE or (op == "key" and text in _MOVES)
        refused = tools.refusal(session, op, text, _export, free)
        if refused:
            return {"result": refused}
    reply = session.send(op, text, nums, image)
    if op in ("save", "pdf") and target and reply["result"] == "ok":
        payload = office.read(session.output(op))
        if op == "save" and kind == "slides":
            payload = mac_slides.write_sections(payload, session.sections)
        with atomic_output(target) as file:
            file.write_bytes(payload)
        if op == "save":
            if not copy:
                session.dirty, session.file = False, (target, _digest(payload))
            _keep(kind, payload, reply)
        record_export(target)
        reply["name"], reply["recent"] = target.name, entry_id(target)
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
        with guard:
            try:
                return Response(dispatch(form.validated_data))
            except (AccessError, ValueError, FileExistsError, JobFailed):
                return Response({"result": "refused"})
            except (OSError, subprocess.SubprocessError):
                return Response({"result": "failed"})
