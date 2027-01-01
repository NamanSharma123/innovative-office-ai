"""Small edits to Office files that the bundled engine has just exported, for settings it has no command for.

Only fixed fragments, chosen by number, are written. Never call this with a file the user picked.
"""
# ruff: noqa: E501 - XML fragments and tables read better on one line

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable

from lxml import etree

_MAX_UNPACKED = 64 * 1024 * 1024
_MAX_PARTS = 2000
MARGINS = ((1440, 1440), (720, 720), (1440, 1080), (1440, 2880))  # top/bottom, left/right in twips
SHEET_MARGINS = ((0.75, 0.7), (0.5, 0.25), (1.0, 1.0))  # top/bottom, left/right in inches
TRANSITIONS = (
    "none", "fade", "push", "wipe", "split", "cover",
)
_TRANSITION_XML = {
    "fade": "<p:fade/>", "push": '<p:push dir="l"/>', "wipe": '<p:wipe dir="l"/>',
    "split": '<p:split orient="vert" dir="out"/>', "cover": '<p:cover dir="l"/>',
}
ANIMATIONS = ("none", "appear", "fade", "fly", "wipe")
_PRESET = {"appear": (1, 0), "fade": (10, 0), "fly": (2, 4), "wipe": (22, 8)}
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_EMU = 635  # in one twip, the unit of the live view
FIELD = re.compile(r"[A-Za-z\u0900-\u097f][A-Za-z0-9 \u0900-\u097f]{0,29}")


def unpack(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > _MAX_PARTS or sum(entry.file_size for entry in entries) > _MAX_UNPACKED:
            raise ValueError("document too large")
        return {entry.filename: archive.read(entry) for entry in entries}


def package(parts: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return out.getvalue()


def _edit(data: bytes, names: Callable[[str], bool], change: Callable[[str], str]) -> bytes:
    parts = unpack(data)
    chosen = [name for name in parts if names(name)]
    if not chosen:
        raise ValueError("part not found")
    for name in chosen:
        parts[name] = change(parts[name].decode("utf-8")).encode("utf-8")
    return package(parts)


def _tree(content: bytes) -> etree._Element:
    return etree.fromstring(content, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))


def _set(tag: str, values: dict[str, str]) -> str:
    """The tag with these attributes replaced; the others stay."""
    for name, value in values.items():
        tag, count = re.subn(rf'(\s{re.escape(name)}=)"[^"]*"', rf'\g<1>"{value}"', tag)
        if not count:
            tag = re.sub(r"\s*(/?>)$", rf' {name}="{value}"\g<1>', tag)
    return tag


# ---- Writer ----------------------------------------------------------------------------------------------------------


def margins(data: bytes, choice: int) -> bytes:
    if not 0 <= choice < len(MARGINS):
        raise ValueError
    upright, sideways = (str(value) for value in MARGINS[choice])
    values = {"w:top": upright, "w:bottom": upright, "w:left": sideways, "w:right": sideways}

    def change(xml: str) -> str:
        xml, count = re.subn(r"<w:pgMar\b[^>]*>", lambda match: _set(match[0], values), xml)
        if not count:
            raise ValueError("no page settings")
        return xml

    return _edit(data, lambda name: name == "word/document.xml", change)


def writer_text(data: bytes) -> str:
    """All text of the document, its headers and its footers, to compare and to find merge fields."""
    found = []
    for name, content in sorted(unpack(data).items()):
        if re.fullmatch(r"word/(?:document|header\d*|footer\d*)\.xml", name):
            for paragraph in _tree(content).iter(_W + "p"):
                found.append("".join(node.text or "" for node in paragraph.iter(_W + "t")))
    return "\n".join(found)


MARK = "ioai_here"
_BORDERS = {0: "", 1: ("top", "left", "bottom", "right"), 2: ("bottom",), 3: ("top", "bottom")}
Paragraphs = list[etree._Element]


def _property(holder: etree._Element, item: etree._Element, before: tuple[str, ...]) -> None:
    """Replaces a property, in front of the ones the file format puts after it."""
    for old in holder.findall(item.tag):
        holder.remove(old)
    place = next((index for index, other in enumerate(holder) if etree.QName(other).localname in before), len(holder))
    holder.insert(place, item)


def _marked(data: bytes) -> tuple[dict[str, bytes], etree._Element, Paragraphs]:
    """The document with the paragraphs that the marker, just set by the engine at the selection, covers."""
    parts = unpack(data)
    root = _tree(parts["word/document.xml"])
    begin = next((item for item in root.iter(_W + "bookmarkStart") if item.get(_W + "name") == MARK), None)
    if begin is None:
        raise ValueError("place not found")
    key, inside, chosen = begin.get(_W + "id"), False, []
    for item in root.iter(_W + "p", _W + "bookmarkStart", _W + "bookmarkEnd"):
        if item.tag == _W + "p":
            if inside:
                chosen.append(item)
        elif item is begin:
            inside = True
            holder = next(item.iterancestors(_W + "p"), None)
            if holder is not None:
                chosen.append(holder)
        elif item.tag == _W + "bookmarkEnd" and item.get(_W + "id") == key:
            break
    for item in [begin, *(end for end in root.iter(_W + "bookmarkEnd") if end.get(_W + "id") == key)]:
        item.getparent().remove(item)
    if not chosen:
        raise ValueError("place not found")
    return parts, root, chosen


def _finished(parts: dict[str, bytes], root: etree._Element) -> bytes:
    parts["word/document.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return package(parts)


def paragraph_border(data: bytes, choice: int) -> bytes:
    if choice not in _BORDERS:
        raise ValueError
    parts, root, chosen = _marked(data)
    for paragraph in chosen:
        look = paragraph.find(_W + "pPr")
        if look is None:
            look = etree.Element(_W + "pPr")
            paragraph.insert(0, look)
        border = etree.Element(_W + "pBdr")
        for side in _BORDERS[choice]:
            line = {"val": "single", "sz": "8", "space": "4", "color": "2048B0"}
            etree.SubElement(border, _W + side, attrib={_W + name: value for name, value in line.items()})
        _property(look, border, ("shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct", "topLinePunct",
                                 "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind",
                                 "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc", "textDirection",
                                 "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr"))
        if not choice:
            look.remove(border)
    return _finished(parts, root)


def contents(data: bytes) -> bytes:
    """A table of contents before the paragraph with the cursor. The engine fills it in when it is asked to update."""
    parts, root, chosen = _marked(data)
    if not any(re.fullmatch(r"Heading ?[1-9]", style.get(_W + "val", "")) for style in root.iter(_W + "pStyle")):
        raise ValueError("no headings")
    line = etree.fromstring(
        f'<w:p xmlns:w="{_W[1:-1]}"><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> TOC '
        '\\o "1-3" \\h </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>Contents</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
    chosen[0].addprevious(line)
    return _finished(parts, root)


def page_look(data: bytes, colour: int | None, border: int | None) -> bytes:
    """A colour behind the pages, or a line around them. -1 and 0 take them away; None leaves that side alone."""
    parts = unpack(data)
    root = _tree(parts["word/document.xml"])
    if colour is not None:
        for old in root.findall(_W + "background"):
            root.remove(old)
        settings = _tree(parts["word/settings.xml"])
        for old in settings.findall(_W + "displayBackgroundShape"):
            settings.remove(old)
        if colour >= 0:
            layer = etree.Element(_W + "background")
            layer.set(_W + "color", f"{colour:06X}")
            root.insert(0, layer)
            place = sum(etree.QName(item).localname in ("writeProtection", "view", "zoom", "removePersonalInformation",
                                                        "removeDateAndTime", "doNotDisplayPageBoundaries") for item in settings)
            settings.insert(place, etree.Element(_W + "displayBackgroundShape"))
        parts["word/settings.xml"] = etree.tostring(settings, xml_declaration=True, encoding="UTF-8", standalone=True)
    if border is not None:
        if not 0 <= border <= 2:
            raise ValueError
        for section in root.iter(_W + "sectPr"):
            box = etree.Element(_W + "pgBorders")
            box.set(_W + "offsetFrom", "page")
            for side in ("top", "left", "bottom", "right"):
                line = {"val": "double" if border == 2 else "single", "sz": "12", "space": "24", "color": "243450"}
                etree.SubElement(box, _W + side, attrib={_W + name: value for name, value in line.items()})
            _property(section, box, ("lnNumType", "pgNumType", "cols", "formProt", "vAlign", "noEndnote", "titlePg",
                                     "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings"))
            if not border:
                section.remove(box)
    return _finished(parts, root)


def headings(data: bytes) -> list[dict[str, object]]:
    """Every heading with its level, and how often its words occur before it, so that a search can go to it."""
    root = _tree(unpack(data)["word/document.xml"])
    before, found = "", []
    for paragraph in root.iter(_W + "p"):
        text = "".join(node.text or "" for node in paragraph.iter(_W + "t"))
        style = paragraph.find(f"{_W}pPr/{_W}pStyle")
        match = re.fullmatch(r"Heading ?([1-9])|(Title)", style.get(_W + "val", "")) if style is not None else None
        if match and text.strip() and len(found) < 300:
            words = text.strip()[:120]
            found.append({"text": words, "level": int(match[1] or 1), "skip": before.casefold().count(words.casefold())})
        before += text + "\n"
    return found


def recipients(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """The typed list: a line of field names, then a line for each person. Tabs as pasted from a sheet, or commas."""
    lines = [line for line in text.replace("\r", "").split("\n") if line.strip()]
    if not 2 <= len(lines) <= 51 or len(text) > 20000:
        raise ValueError
    mark = "\t" if "\t" in lines[0] else ","
    fields = [name.strip() for name in lines[0].split(mark)]
    if not 1 <= len(fields) <= 12 or len(set(fields)) != len(fields) or not all(map(FIELD.fullmatch, fields)):
        raise ValueError
    people = []
    for line in lines[1:]:
        values = [value.strip() for value in line.split(mark)]
        if len(values) > len(fields) or any(len(value) > 200 or "\u00ab" in value for value in values):
            raise ValueError
        people.append(dict(zip(fields, values + [""] * (len(fields) - len(values)), strict=True)))
    return fields, people


def join_pdfs(files: list[bytes]) -> bytes:
    """The letters the engine has just written, one after another."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for content in files:
        if not content.startswith(b"%PDF-"):
            raise ValueError
        writer.append(io.BytesIO(content))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# ---- Sheets ----------------------------------------------------------------------------------------------------------


def sheet_page(data: bytes, sheet: int, landscape: int, choice: int) -> bytes:
    if landscape not in (0, 1) or not 0 <= choice < len(SHEET_MARGINS) or not 0 <= sheet < 30:
        raise ValueError
    upright, sideways = (str(value) for value in SHEET_MARGINS[choice])
    turned = "landscape" if landscape else "portrait"

    def change(xml: str) -> str:
        xml, first = re.subn(r"<pageMargins\b[^>]*>", lambda match: _set(match[0], {
            "top": upright, "bottom": upright, "left": sideways, "right": sideways}), xml)
        xml, second = re.subn(r"<pageSetup\b[^>]*>", lambda match: _set(match[0], {"orientation": turned}), xml)
        if not first or not second:
            raise ValueError("no page settings")
        return xml

    return _edit(data, lambda name: name == f"xl/worksheets/sheet{sheet + 1}.xml", change)


# ---- Slides ----------------------------------------------------------------------------------------------------------


def _slide_name(name: str, slide: int | None) -> bool:
    match = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
    return bool(match) and (slide is None or int(match[1]) == slide + 1)


def _tail(xml: str) -> tuple[str, str]:
    head, end, tail = xml.partition("</p:cSld>")
    if not end:
        raise ValueError("not a slide")
    return head + end, tail


def _without_transition(tail: str) -> str:
    tail = re.sub(r"<mc:AlternateContent\b(?:(?!</mc:AlternateContent>).)*<p:transition\b.*?</mc:AlternateContent>",
                  "", tail, flags=re.DOTALL)
    return re.sub(r"<p:transition\b[^>]*/>|<p:transition\b.*?</p:transition>", "", tail, flags=re.DOTALL)


def _before(tail: str, marks: tuple[str, ...], addition: str) -> str:
    """The addition goes before the first of these elements, in the order the file format asks for."""
    places = [tail.find(mark) for mark in (*marks, "</p:sld>") if mark in tail]
    if not places:
        raise ValueError("not a slide")
    place = min(places)
    return tail[:place] + addition + tail[place:]


def transition(data: bytes, slide: int | None, choice: int) -> bytes:
    """The effect with which a slide appears. `slide` None means every slide."""
    if not 0 <= choice < len(TRANSITIONS):
        raise ValueError
    effect = _TRANSITION_XML.get(TRANSITIONS[choice], "")

    def change(xml: str) -> str:
        head, tail = _tail(xml)
        timed = re.search(r'<p:transition\b[^>]*?(\sadvTm="\d{1,7}")', tail)  # the time of the slide stays
        time = timed[1] if timed else ""
        addition = f'<p:transition spd="med"{time}>{effect}</p:transition>' if effect or time else ""
        return head + _before(_without_transition(tail), ("<p:timing", "<p:extLst"), addition)

    return _edit(data, lambda name: _slide_name(name, slide), change)


def _objects(xml: str) -> list[str]:
    tree = _tree(xml.encode()).find(f"{_P}cSld/{_P}spTree")
    found = []
    for item in [] if tree is None else tree:
        if item.tag in (_P + "nvGrpSpPr", _P + "grpSpPr"):
            continue
        properties = next(item.iter(_P + "cNvPr"), None)
        if properties is not None and (properties.get("id") or "").isdigit():
            found.append(str(properties.get("id")))
    return found[:20]


def _effect(shape: str, name: str, number: int) -> str:
    preset, subtype = _PRESET[name]
    target = f'<p:tgtEl><p:spTgt spid="{shape}"/></p:tgtEl>'
    extra = ""
    if name in ("fade", "wipe"):
        motion = "fade" if name == "fade" else "wipe(left)"
        extra = (f'<p:animEffect transition="in" filter="{motion}"><p:cBhvr><p:cTn id="{number + 4}" dur="500"/>'
                 f"{target}</p:cBhvr></p:animEffect>")
    if name == "fly":
        for step, (axis, start) in enumerate((("ppt_x", "#ppt_x"), ("ppt_y", "1+#ppt_h/2"))):
            extra += (
                f'<p:anim calcmode="lin" valueType="num"><p:cBhvr additive="base"><p:cTn id="{number + 4 + step}" '
                f'dur="500" fill="hold"/>{target}<p:attrNameLst><p:attrName>{axis}</p:attrName></p:attrNameLst>'
                f'</p:cBhvr><p:tavLst><p:tav tm="0"><p:val><p:strVal val="{start}"/></p:val></p:tav>'
                f'<p:tav tm="100000"><p:val><p:strVal val="#{axis}"/></p:val></p:tav></p:tavLst></p:anim>')
    at_once = '<p:stCondLst><p:cond delay="0"/></p:stCondLst>'
    return (
        f'<p:par><p:cTn id="{number}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>'
        f'<p:childTnLst><p:par><p:cTn id="{number + 1}" fill="hold">{at_once}<p:childTnLst><p:par>'
        f'<p:cTn id="{number + 2}" presetID="{preset}" presetClass="entr" presetSubtype="{subtype}" fill="hold" '
        f'nodeType="clickEffect">{at_once}<p:childTnLst><p:set><p:cBhvr><p:cTn id="{number + 3}" dur="1" fill="hold">'
        f"{at_once}</p:cTn>{target}<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>"
        f'<p:to><p:strVal val="visible"/></p:to></p:set>{extra}</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>'
        "</p:par></p:childTnLst></p:cTn></p:par>")


def animate(data: bytes, slide: int, choice: int) -> bytes:
    """Every object of the slide enters with this effect, one click after another."""
    if not 0 <= choice < len(ANIMATIONS):
        raise ValueError
    name = ANIMATIONS[choice]

    def change(xml: str) -> str:
        head, tail = _tail(xml)
        tail = re.sub(r"<p:timing\b[^>]*/>|<p:timing\b.*?</p:timing>", "", tail, flags=re.DOTALL)
        if name == "none":
            return head + tail
        shapes = _objects(xml)
        if not shapes:
            raise ValueError("nothing to animate")
        steps = "".join(_effect(shape, name, 3 + 6 * index) for index, shape in enumerate(shapes))
        moves = "".join(
            f'<p:{side}CondLst><p:cond evt="{event}" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond>'
            f"</p:{side}CondLst>"
            for side, event in (("prev", "onPrev"), ("next", "onNext")))
        timing = (
            '<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
            '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
            f"{steps}</p:childTnLst></p:cTn>{moves}</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>")
        return head + _before(tail, ("<p:extLst",), timing)

    return _edit(data, lambda part: _slide_name(part, slide), change)


def effects(data: bytes) -> list[dict[str, object]]:
    """For each slide in order: its transition, and how many objects enter with an animation."""
    slides = {name: content for name, content in unpack(data).items() if _slide_name(name, None)}
    found = []
    for name in sorted(slides, key=lambda item: int("".join(filter(str.isdigit, item)))):
        _, tail = _tail(slides[name].decode())
        match = re.search(r"<p:transition\b[^>]*>\s*<p:([a-zA-Z]+)", tail)
        kind = match[1] if match and match[1] in TRANSITIONS else "none"
        timed = re.search(r'<p:transition\b[^>]*\badvTm="(\d{1,7})"', tail)
        found.append({"transition": TRANSITIONS.index(kind), "animations": tail.count('presetClass="entr"'),
                      "seconds": round(int(timed[1]) / 1000) if timed else 0})
    return found


def draw(data: bytes, slide: int, strokes: str, colour: int, width: int) -> bytes:
    """Freehand strokes as shapes of the slide: the engine leaves its own pen strokes out of a PPTX."""

    def change(xml: str) -> str:
        used = max(map(int, re.findall(r'<p:cNvPr\b[^>]*\bid="(\d{1,9})"', xml)), default=1)
        shapes = ""
        for index, stroke in enumerate(strokes.split(";"), used + 1):
            numbers = [int(value) * _EMU for value in stroke.split(" ")]
            across, down = numbers[::2], numbers[1::2]
            left, top = min(across), min(down)
            wide, high = max(max(across) - left, 1), max(max(down) - top, 1)
            points = [f'<a:pt x="{x - left}" y="{y - top}"/>' for x, y in zip(across, down, strict=True)]
            path = f"<a:moveTo>{points[0]}</a:moveTo>" + "".join(f"<a:lnTo>{point}</a:lnTo>" for point in points[1:])
            shapes += (
                f'<p:sp><p:nvSpPr><p:cNvPr id="{index}" name="Pen {index}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>'
                f'<a:xfrm><a:off x="{left}" y="{top}"/><a:ext cx="{wide}" cy="{high}"/></a:xfrm><a:custGeom><a:avLst/>'
                f'<a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/><a:pathLst><a:path w="{wide}" '
                f'h="{high}" fill="none">{path}</a:path></a:pathLst></a:custGeom><a:noFill/><a:ln w="{width * 360}" '
                f'cap="rnd"><a:solidFill><a:srgbClr val="{colour:06X}"/></a:solidFill><a:round/></a:ln></p:spPr>'
                "</p:sp>")
        place = xml.rfind("</p:spTree>")
        if place < 0:
            raise ValueError("not a slide")
        return xml[:place] + shapes + xml[place:]

    return _edit(data, lambda name: _slide_name(name, slide), change)
