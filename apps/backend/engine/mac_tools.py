"""The larger editor tools of the Mac editor. Each is a fixed command or a checked change to the engine's own export."""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from engine import mac_charts, mac_formula, mac_sheets, mac_slides, mac_spelling
from engine import mac_rewrite as rewrite
from engine.text_documents import clean

if TYPE_CHECKING:
    from engine.mac_live import Session

Rebuild = Callable[[Callable[[bytes], bytes]], dict[str, Any]]

ICONS = ("heart", "smiley", "sun", "moon", "lightning", "cloud", "flower")
# Commands that go to the engine as they are, with checked arguments.
COMMANDS = {
    "writer": {*ICONS, "spacing", "shade", "demote", "promote", "link", "equation", "boxed", "section",
               "columnsection", "painter"},
    "sheets": {*ICONS, "goto", "formula", "rowheight", "colwidth", "fitrows", "timeformat", "nameit", "movesheet",
               "filldown", "fillright", "fillseries", "autofill", "peek"},
    "slides": {*ICONS, "connector", "forward", "backward"},
}
# Steps of a larger tool. A request can never name them.
INTERNAL = {"writer": {"mark", "top", "updateindex"}, "sheets": set(), "slides": set()}
# Work on the exported file, or questions about it.
TOOLS = {
    "writer": {"paraborder", "toc", "pagecolour", "pageborder", "outline", "jump", "spelling"},
    "sheets": {"rule", "validation", "choices", "protect", "pivot", "headings", "hiderows", "dedupe", "splittext",
               "filllike", "chartof"},
    "slides": {"background", "dress", "slidenumbers", "master", "place", "object", "notes", "timing", "sections",
               "chartof", "recording"},
}
NO_CHANGE = frozenset({"painter", "goto", "peek", "top"})
SHEET_LEVEL = frozenset({"addsheet", "renamesheet", "copysheet", "removesheet", "movesheet"})
SPACINGS = (0, -18, 18, 35, 71)  # between letters: hundredths of a millimetre, half a point each
_EQUATION = re.compile(r"[A-Za-z0-9 +\-*/=<>(){}\[\]^_.,|%#\"~`:;!']{1,400}")
_NAME = re.compile(r"[A-Za-z_\u0900-\u097f][A-Za-z0-9_\u0900-\u097f]{0,40}")
_ADDRESS = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}(?::[A-Z]{1,3}[1-9][0-9]{0,6})?")
_CELL_LIKE = re.compile(r"[A-Za-z]{1,3}[0-9]+|[RrCc]")


def _value(kind: str, value: object) -> dict[str, Any]:
    return {"type": kind, "value": value}


def web_address(raw: str) -> str:
    """A link may only name a web page or a mail address. It is written into the document, never opened here."""
    raw = raw.strip()
    if len(raw) > 500 or not raw.isascii() or not raw.isprintable() or " " in raw:
        raise ValueError
    parts = urlsplit(raw)
    if parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc:
        return raw
    if parts.scheme == "mailto" and re.fullmatch(r"[^@/?\s]+@[^@/?\s]+", parts.path) and not parts.query:
        return raw
    raise ValueError


def address(text: str) -> str:
    text = text.strip().upper().replace("$", "")
    if not _ADDRESS.fullmatch(text):
        raise ValueError
    for part in text.split(":"):
        row, column = mac_sheets.place(part)
        if row > 1048576 or column > 16384:
            raise ValueError
    return text


def arguments(op: str, text: str, box: list[int], colours: tuple[int, ...]) -> tuple[list[int], bytes]:
    """What the engine gets for one of COMMANDS or INTERNAL. Anything unexpected is a ValueError."""
    a, b, _, _ = box
    args: dict[str, Any] = {}
    if op == "spacing":
        args = {"Spacing": _value("short", SPACINGS[a])}
    elif op == "shade":
        args = {"BackgroundColor": _value("long", colours[a])}
    elif op == "link":
        label, _, target = text.partition("\n")
        label, target = label.strip(), web_address(target)
        if not label or len(label) > 200 or clean(label) != label:
            raise ValueError
        args = {"Hyperlink.Text": _value("string", label), "Hyperlink.URL": _value("string", target),
                "Hyperlink.Type": _value("long", 1)}
    elif op == "equation":
        if not _EQUATION.fullmatch(text) or not text.strip():
            raise ValueError
        return box, text.strip().encode("ascii")
    elif op == "boxed":
        if not text.strip() or len(text) > 500 or "\n" in text or clean(text) != text:
            raise ValueError
        return box, text.strip().encode()
    elif op == "section":
        args = {"Kind": _value("short", 3), "TemplateName": _value("string", "Default Page Style"),
                "PageNumber": _value("unsigned short", 1), "PageNumberFilled": _value("boolean", True)}
    elif op == "columnsection":
        if not 2 <= a <= 3:
            raise ValueError
        args = {"RegionName": _value("string", "Columns"), "Columns": _value("short", a)}
    elif op == "mark":
        args = {"Bookmark": _value("string", rewrite.MARK)}
    elif op == "goto":
        args = {"ToPoint": _value("string", address(text))}
    elif op == "formula":
        # Checked against the open workbook before it comes here; the engine never sees another text.
        args = {"StringName": _value("string", text)}
    elif op in ("rowheight", "colwidth"):
        if not 100 <= a <= 15000:
            raise ValueError
        args = {"RowHeight" if op == "rowheight" else "ColumnWidth": _value("unsigned short", a)}
    elif op == "nameit":
        name, _, where = text.partition("\n")
        if not _NAME.fullmatch(name) or _CELL_LIKE.fullmatch(name) or name.upper() in mac_formula.FUNCTIONS:
            raise ValueError
        args = {"Name": _value("string", name), "Symbol": _value("string", where)}
    elif op == "movesheet":
        if not 1 <= a <= 31:
            raise ValueError
        # The engine looks for the workbook by its title. Under any other name it would move the worksheet out of it.
        if text not in ("input", "saved"):
            raise ValueError
        args = {"DocName": _value("string", text), "Index": _value("unsigned short", a),
                "Copy": _value("boolean", False)}
    elif op == "fillseries":
        if not 1 <= a <= 10000 or b > 1:
            raise ValueError
        args = {name: _value("string", value) for name, value in {
            "FillDir": "R" if b else "B", "FillCmd": "L", "FillStep": str(a), "FillDateCmd": "", "FillStart": "",
            "FillMax": ""}.items()}
    elif op == "autofill":
        end = address(text)
        if ":" in end:
            raise ValueError
        args = {"EndCell": _value("string", re.sub(r"([A-Z]+)([0-9]+)", r"$\1$\2", end))}
    return box, json.dumps(args).encode() if args else b""


def _absolute(where: str) -> str:
    return ":".join(re.sub(r"([A-Z]+)([0-9]+)", r"$\1$\2", part) for part in where.split(":"))


def prepare(session: Session, op: str, text: str, export: Callable[[Session], bytes]) -> str:
    """Fills in what depends on the open workbook: its worksheets, its named ranges and the chosen cells."""
    if op == "formula":
        try:
            return mac_formula.check(text, session.names, session.ranges)
        except ValueError:
            # The name may have been made since, or have come with the file.
            session.ranges = mac_sheets.range_names(export(session))
            return mac_formula.check(text, session.names, session.ranges)
    if op == "movesheet":
        return session.title
    if op == "nameit":
        sheet = session.names[session.part].replace("'", "''")
        session.ranges.append(text.strip())
        return f"{text.strip()}\n$'{sheet}'.{_absolute(session.chosen())}"
    return text


def run(session: Session, op: str, data: dict[str, Any], colours: tuple[int, ...],
        export: Callable[[Session], bytes], rebuild: Rebuild) -> dict[str, Any]:
    if op not in TOOLS[session.kind]:
        raise ValueError
    tool = {"writer": _writer, "sheets": _sheets, "slides": _slides}[session.kind]
    return tool(session, op, data, colours, export, rebuild)


def refusal(session: Session, op: str, text: str, export: Callable[[Session], bytes], free: bool) -> str:
    """Why this step may not happen in the worksheet in view, or nothing.

    The engine answers typing in a protected cell with a dialog that nobody could close here, and it takes pasted values
    without looking at the rules for a cell. Both are therefore decided before the engine is asked.
    """
    if free or op in SHEET_LEVEL:
        return ""
    if session.guards is None:
        session.guards = mac_sheets.guards(export(session))
    protected, rules = session.guards
    if session.part in protected:
        return "protected"
    if op in ("text", "formula") and not mac_sheets.allowed(rules, session.part, session.chosen(), text):
        return "not_allowed"
    if op not in ("text", "key") and (protected or rules):
        session.guards = None  # rows, columns or worksheets may have moved
    return ""


def _writer(session: Session, op: str, data: dict[str, Any], colours: tuple[int, ...],
            export: Callable[[Session], bytes], rebuild: Rebuild) -> dict[str, Any]:
    a, text = data["x"], data["text"]
    if op == "outline":
        return {"result": "ok", "headings": rewrite.headings(export(session))}
    if op == "jump":
        if not 0 <= a <= 100 or not text.strip() or len(text) > 200:
            raise ValueError
        reply = session.send("top")
        for _ in range(a + 1):
            reply = session.send("find", text)
        return reply
    if op == "spelling":
        words = mac_spelling.check(rewrite.writer_text(export(session)), text)
        return {"result": "ok", "words": words}
    if op == "pagecolour":
        return rebuild(lambda file: rewrite.page_look(file, colours[a], None))
    if op == "pageborder":
        return rebuild(lambda file: rewrite.page_look(file, None, a))
    session.send("mark")
    if op == "paraborder":
        return rebuild(lambda file: rewrite.paragraph_border(file, a))
    try:
        rebuild(rewrite.contents)
    except ValueError:
        session.send("undo")
        return {"result": "no_headings"}
    return {"result": "contents"}


def _sheets(session: Session, op: str, data: dict[str, Any], colours: tuple[int, ...],
            export: Callable[[Session], bytes], rebuild: Rebuild) -> dict[str, Any]:
    a, b, c, d, text = data["x"], data["y"], data["width"], data["height"], data["text"]
    part, chosen = session.part, session.chosen()
    file = export(session)
    if op == "choices":
        return {"result": "ok", "choices": mac_sheets.choices(file, part, chosen)}
    if op == "headings":
        return {"result": "ok", "headings": mac_sheets.headings(file, part, chosen), "range": chosen}
    if op != "protect" and mac_sheets.is_protected(file, part):
        return {"result": "protected"}
    count = 0
    if op == "protect":
        changed = mac_sheets.protect(file, part, a)
    elif op == "rule":
        if not 0 <= a <= len(mac_sheets.RULES):
            raise ValueError
        changed = mac_sheets.rule(file, part, chosen, a, text)
    elif op == "validation":
        if not 0 <= a <= 3:
            raise ValueError
        changed = mac_sheets.validation(file, part, chosen, a, text)
    elif op == "pivot":
        changed = mac_sheets.pivot(file, part, chosen, [a, b - 1, c], d)
    elif op == "hiderows":
        changed = mac_sheets.hide_rows(file, part, chosen, text)
    elif op == "dedupe":
        changed, count = mac_sheets.without_duplicates(file, part, chosen)
    elif op == "splittext":
        if not 0 <= a < len(mac_sheets.DELIMITERS):
            raise ValueError
        changed = mac_sheets.split_text(file, part, chosen, mac_sheets.DELIMITERS[a])
    elif op == "filllike":
        changed, count = mac_sheets.fill_like(file, part, chosen)
    else:
        changed = mac_charts.in_sheet(file, part, chosen, a, b, c, text.strip())
    return {**rebuild(lambda _: changed), "count": count}


def _slides(session: Session, op: str, data: dict[str, Any], colours: tuple[int, ...],
            export: Callable[[Session], bytes], rebuild: Rebuild) -> dict[str, Any]:
    a, b, text, part = data["x"], data["y"], data["text"], session.part
    if op == "sections":
        name = text.strip()
        if len(name) > 40 or not name.isprintable() or not 0 <= a < session.parts:
            raise ValueError
        session.fit_sections()
        session.sections[a] = name
        session.dirty = True
        return {"result": "ok", "sections": session.sections}
    if op == "object":
        return {"result": "ok", "place": mac_slides.object_place(export(session), part, session.object())}
    if op == "recording":
        parts = rewrite.unpack(export(session))
        names = mac_slides.recordings(parts, a)
        if not 0 <= b < len(names):
            raise ValueError
        ending = "." + names[b].rsplit(".", 1)[1]
        return {"result": "ok", "type": mac_slides.VIDEO.get(ending) or mac_slides.AUDIO[ending],
                "data": base64.b64encode(parts[names[b]]).decode()}
    if op == "background":
        change = lambda file: mac_slides.background(file, None if b else part, colours[a])  # noqa: E731
    elif op == "dress":
        change = lambda file: mac_slides.dress(file, a - 1, b - 1)  # noqa: E731
    elif op == "slidenumbers":
        change = lambda file: mac_slides.numbers(file, a)  # noqa: E731
    elif op == "master":
        change = lambda file: mac_slides.master(file, text, colours[a])  # noqa: E731
    elif op == "place":
        old, wanted = session.object(), [a, b, data["width"], data["height"]]
        turn = int(text) if re.fullmatch(r"-?[0-9]{1,3}", text) else 0
        change = lambda file: mac_slides.place_object(file, part, old, wanted, turn)  # noqa: E731
    elif op == "notes":
        change = lambda file: mac_slides.write_notes(file, part, text)  # noqa: E731
    elif op == "timing":
        change = lambda file: mac_slides.timing(file, None if b else part, a)  # noqa: E731
    else:
        title, _, table = text.partition("\n")
        change = lambda file: mac_charts.in_slide(file, part, table, a, b, data["width"], title.strip())  # noqa: E731
    return rebuild(change)


def effects(session: Session, file: bytes) -> list[dict[str, object]]:
    """For each slide: transition, animations, seconds, the speaker's notes, its section and its recordings."""
    parts = rewrite.unpack(file)
    session.fit_sections()
    return [{**item, "notes": mac_slides.read_notes(parts, number), "section": session.sections[number],
             "recordings": [name.rsplit(".", 1)[1] for name in mac_slides.recordings(parts, number)]}
            for number, item in enumerate(rewrite.effects(file))]
