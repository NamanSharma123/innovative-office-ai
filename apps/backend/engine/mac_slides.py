"""Slide tools for files the bundled engine has just exported: looks, notes, timing, sections, numbers and media.

Fixed fragments and checked numbers only; text from the user goes through the XML library.
"""
# ruff: noqa: E501 - XML fragments and tables read better on one line

from __future__ import annotations

import io
import re

from lxml import etree

from engine.mac_rewrite import _before, _edit, _slide_name, _tail, package, unpack
from engine.mac_sheets import R, declare, declare_extension, relate, text_of, tree

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
_a, _p = f"{{{A}}}", f"{{{P}}}"
_SPACES = f'xmlns:a="{A}" xmlns:p="{P}" xmlns:r="{R}"'
TWIP = 635
# Name, background, title colour, text colour, accent.
PALETTES = (("White", "FFFFFF", "233680", "243450", "2048B0"), ("Night", "14213D", "FFFFFF", "DDE5F2", "FCA311"),
            ("Forest", "F3F8F2", "1B5E3A", "23402F", "3C9D5B"), ("Sunset", "FFF6EC", "A33B0A", "4A2C1A", "E8762D"),
            ("Slate", "ECEFF3", "2F3B4C", "3A4656", "5B7FA6"), ("Plum", "FAF3FA", "6B2377", "42264A", "A34FB5"))
FONTS = (("Arial", "Arial"), ("Georgia", "Arial"), ("Times New Roman", "Times New Roman"), ("Verdana", "Verdana"),
         ("Helvetica", "Georgia"))
THEMES = ((0, 0), (1, 0), (2, 1), (3, 1), (4, 3), (5, 4))  # a palette and a pair of fonts
VIDEO = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime"}
AUDIO = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav"}
MEDIA_LIMIT = 5 * 1024 * 1024


def _slides(parts: dict[str, bytes]) -> list[str]:
    names = [name for name in parts if _slide_name(name, None)]
    return sorted(names, key=lambda name: int("".join(filter(str.isdigit, name))))


def _fill(colour: str) -> str:
    return f"<a:solidFill><a:srgbClr val=\"{colour}\"/></a:solidFill>"


def background(data: bytes, slide: int | None, colour: int) -> bytes:
    """A colour behind one slide or all of them. -1 takes it away."""

    def change(xml: str) -> str:
        xml = re.sub(r"<p:bg>.*?</p:bg>", "", xml, count=1, flags=re.DOTALL)
        if colour < 0:
            return xml
        layer = f"<p:bg><p:bgPr>{_fill(f'{colour:06X}')}<a:effectLst/></p:bgPr></p:bg>"
        return re.sub(r"(<p:cSld\b[^>]*>)", lambda match: match[1] + layer, xml, count=1)

    return _edit(data, lambda name: _slide_name(name, slide), change)


def _size(run: etree._Element) -> int:
    look = run.find(_a + "rPr")
    return int(look.get("sz", "1800")) if look is not None else 1800


def _titles(root: etree._Element) -> set[etree._Element]:
    """The boxes that act as the title: marked so, or the one with the largest letters."""
    boxes = [item for item in root.iter(_p + "sp") if item.find(_p + "txBody") is not None]
    marked = {box for box in boxes for mark in box.iter(_p + "ph") if mark.get("type") in ("title", "ctrTitle")}
    if marked:
        return marked
    sizes = {box: max((_size(run) for run in box.iter(_a + "r")), default=0) for box in boxes}
    biggest = max(sizes.values(), default=0)
    return {box for box, size in sizes.items() if size == biggest and size > 2200}


def _dress(root: etree._Element, colours: tuple[str, str] | None, fonts: tuple[str, str] | None) -> None:
    titles = _titles(root)
    for box in root.iter(_p + "sp"):
        if any(node.tag == _a + "fld" for node in box.iter()):
            continue
        first = 0 if box in titles else 1
        for look in (*box.iter(_a + "rPr"), *box.iter(_a + "endParaRPr")):
            if colours:
                for old in look.findall(_a + "solidFill"):
                    look.remove(old)
                fill = etree.Element(_a + "solidFill")
                etree.SubElement(fill, _a + "srgbClr", val=colours[first])
                line = look.find(_a + "ln")
                look.insert(0 if line is None else 1, fill)
            if fonts:
                old = look.find(_a + "latin")
                if old is None:
                    old = etree.Element(_a + "latin")
                    after = [index for index, item in enumerate(look) if etree.QName(item).localname in (
                        "ln", "noFill", "solidFill", "gradFill", "effectLst", "highlight", "uLnTx", "uLn", "uFillTx",
                        "uFill")]
                    look.insert(max(after, default=-1) + 1, old)
                old.attrib.clear()
                old.set("typeface", fonts[first])


def dress(data: bytes, palette: int, pair: int) -> bytes:
    """Colours and fonts for every slide and its master. -1 leaves that side as it is."""
    if not -1 <= palette < len(PALETTES) or not -1 <= pair < len(FONTS):
        raise ValueError
    if palette >= 0:
        data = background(data, None, int(PALETTES[palette][1], 16))
    parts = unpack(data)
    colours = PALETTES[palette][2:4] if palette >= 0 else None
    fonts = FONTS[pair] if pair >= 0 else None
    for name in _slides(parts):
        root = tree(parts[name])
        _dress(root, colours, fonts)
        parts[name] = text_of(root)
    for name in [name for name in parts if re.fullmatch(r"ppt/theme/theme\d+\.xml", name)]:
        root = tree(parts[name])
        if palette >= 0:
            label, back, title, body, accent = PALETTES[palette]
            root.set("name", label)
            for slot, value in (("lt1", back), ("dk1", body), ("dk2", title), ("accent1", accent)):
                for item in root.iter(_a + slot):
                    for old in list(item):
                        item.remove(old)
                    etree.SubElement(item, _a + "srgbClr", val=value)
        if fonts:
            for slot, value in zip(("majorFont", "minorFont"), fonts, strict=True):
                for item in root.iter(_a + slot):
                    latin = item.find(_a + "latin")
                    if latin is not None:
                        latin.set("typeface", value)
        parts[name] = text_of(root)
    return package(parts)


def _text_box(number: int, name: str, box: tuple[int, int, int, int], inside: str, align: str) -> str:
    x, y, wide, high = box
    return (f'<p:sp {_SPACES}><p:nvSpPr><p:cNvPr id="{number}" name="{name}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{wide}" cy="{high}"/></a:xfrm><a:prstGeom prst="rect">'
            f'<a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p>'
            f'<a:pPr algn="{align}"/>{inside}</a:p></p:txBody></p:sp>')


def _page(parts: dict[str, bytes]) -> tuple[int, int]:
    match = re.search(r'<p:sldSz\b[^>]*\bcx="(\d+)"[^>]*\bcy="(\d+)"', parts["ppt/presentation.xml"].decode())
    if not match:
        raise ValueError
    return int(match[1]), int(match[2])


def _add(xml: str, shape: str) -> str:
    at = xml.rfind("</p:spTree>")
    if at < 0:
        raise ValueError
    return xml[:at] + shape + xml[at:]


def _next(xml: str) -> int:
    return max(map(int, re.findall(r'<p:cNvPr\b[^>]*\bid="(\d{1,9})"', xml)), default=1) + 1


def numbers(data: bytes, on: int) -> bytes:
    """The number of the slide in its lower right corner, on every slide."""
    parts = unpack(data)
    wide, high = _page(parts)
    for name in _slides(parts):
        root = tree(parts[name])
        for box in list(root.iter(_p + "sp")):
            if any(item.get("type") == "slidenum" for item in box.iter(_a + "fld")):
                box.getparent().remove(box)
        xml = text_of(root).decode()
        if on:
            field = ('<a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum"><a:rPr lang="en-US" sz="1200">'
                     f'{_fill("7F7F7F")}</a:rPr><a:t>‹#›</a:t></a:fld>')
            box_ = (wide - 1300000, high - 480000, 1100000, 370000)
            xml = _add(xml, _text_box(_next(xml), "Slide number", box_, field, "r"))
        parts[name] = xml.encode()
    return package(parts)


def master(data: bytes, footer: str, colour: int) -> bytes:
    """What every slide shares: a band of colour at the foot and a line of text on it. Empty and -1 remove them."""
    footer = footer.strip()
    if len(footer) > 80 or not footer.isprintable():
        raise ValueError
    parts = unpack(data)
    wide, high = _page(parts)
    names = [name for name in parts if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", name)]
    # The engine drops the names of shapes, so an earlier band and footer are known by where they stand. With more than
    # one slide it also moves them from the master into the layouts.
    layouts = [name for name in parts if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", name)]
    for name in names + layouts:
        root = tree(parts[name])
        shapes = root.find(f"{_p}cSld/{_p}spTree")
        for box in list(shapes.findall(_p + "sp")):
            corner = box.find(f"{_p}spPr/{_a}xfrm/{_a}off")
            if corner is not None and int(corner.get("y")) >= high - 420000 and box.find(".//" + _p + "ph") is None:
                shapes.remove(box)
        if name in layouts:
            parts[name] = text_of(root)
            continue
        if colour >= 0:
            shapes.append(etree.fromstring(
                f'<p:sp {_SPACES}><p:nvSpPr><p:cNvPr id="{_next(text_of(root).decode())}" name="Band"/><p:cNvSpPr/><p:nvPr/>'
                f'</p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="{high - 400000}"/><a:ext cx="{wide}" cy="400000"/></a:xfrm>'
                f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{_fill(f"{colour:06X}")}<a:ln><a:noFill/></a:ln></p:spPr>'
                "</p:sp>"))
        if footer:
            ink = "FFFFFF" if colour >= 0 and _dark(colour) else "404040"
            run = f'<a:r><a:rPr lang="en-US" sz="1200">{_fill(ink)}</a:rPr><a:t/></a:r>'
            box_ = etree.fromstring(_text_box(_next(text_of(root).decode()), "Footer",
                                              (300000, high - 390000, wide - 1900000, 370000), run, "l"))
            next(box_.iter(_a + "t")).text = footer
            shapes.append(box_)
        parts[name] = text_of(root)
    if not names:
        raise ValueError
    return package(parts)


def _dark(colour: int) -> bool:
    return (colour >> 16) * 0.3 + (colour >> 8 & 255) * 0.6 + (colour & 255) * 0.1 < 140


# ---- One object --------------------------------------------------------------------------------------------------------


def _found(root: etree._Element, box: list[int]) -> etree._Element:
    """The object that stands at this place, given in the units of the live view."""
    best, distance = None, 400 * TWIP
    shapes = root.find(f"{_p}cSld/{_p}spTree")
    for item in shapes:
        frame = item.find(f"{_p}spPr/{_a}xfrm")
        frame = frame if frame is not None else item.find(f"{_p}grpSpPr/{_a}xfrm")
        frame = frame if frame is not None else item.find(_p + "xfrm")
        if frame is None or frame.find(_a + "off") is None:
            continue
        corner, size = frame.find(_a + "off"), frame.find(_a + "ext")
        x, y, wide, high = (int(corner.get("x")), int(corner.get("y")), int(size.get("cx")), int(size.get("cy")))
        turned = abs(int(frame.get("rot", "0"))) / 60000 % 180
        if turned:
            # The view reports the upright box around a turned object; both have the same centre.
            gap = abs(x + wide / 2 - (box[0] + box[2] / 2) * TWIP) + abs(y + high / 2 - (box[1] + box[3] / 2) * TWIP)
        else:
            gap = sum(abs(own - given * TWIP) for own, given in zip((x, y, wide, high), box, strict=True)) / 2
        if gap < distance:
            best, distance = frame, gap
    if best is None:
        raise ValueError("no object")
    return best


def place_object(data: bytes, slide: int, box: list[int], wanted: list[int], turn: int) -> bytes:
    """Moves, resizes and turns the selected object. Places in the units of the live view, the turn in degrees."""
    if not -360 <= turn <= 360 or not all(0 <= value <= 50000 for value in wanted) or min(wanted[2:]) < 50:
        raise ValueError
    parts = unpack(data)
    name = f"ppt/slides/slide{slide + 1}.xml"
    root = tree(parts[name])
    frame = _found(root, box)
    frame.find(_a + "off").set("x", str(wanted[0] * TWIP))
    frame.find(_a + "off").set("y", str(wanted[1] * TWIP))
    frame.find(_a + "ext").set("cx", str(wanted[2] * TWIP))
    frame.find(_a + "ext").set("cy", str(wanted[3] * TWIP))
    if turn % 360:
        frame.set("rot", str(turn % 360 * 60000))
    else:
        frame.attrib.pop("rot", None)
    parts[name] = text_of(root)
    return package(parts)


def object_place(data: bytes, slide: int, box: list[int]) -> list[int]:
    """Place, size and turn of the selected object, as `place_object` takes them."""
    frame = _found(tree(unpack(data)[f"ppt/slides/slide{slide + 1}.xml"]), box)
    corner, size = frame.find(_a + "off"), frame.find(_a + "ext")
    numbers_ = [int(corner.get("x")), int(corner.get("y")), int(size.get("cx")), int(size.get("cy"))]
    return [*(max(0, round(value / TWIP)) for value in numbers_), round(int(frame.get("rot", "0")) / 60000)]


# ---- Speaking: notes, timing, sections ----------------------------------------------------------------------------------


def _notes_path(parts: dict[str, bytes], slide: int) -> str:
    rels = f"ppt/slides/_rels/slide{slide + 1}.xml.rels"
    if rels not in parts:
        return ""
    for item in tree(parts[rels]):
        if item.get("Type", "").endswith("/notesSlide"):
            return "ppt/notesSlides/" + item.get("Target").rsplit("/", 1)[1]
    return ""


def _notes_body(root: etree._Element) -> etree._Element | None:
    for box in root.iter(_p + "sp"):
        for mark in box.iter(_p + "ph"):
            if mark.get("type") == "body":
                return box.find(_p + "txBody")
    return None


def read_notes(parts: dict[str, bytes], slide: int) -> str:
    path = _notes_path(parts, slide)
    body = _notes_body(tree(parts[path])) if path in parts else None
    if body is None:
        return ""
    return "\n".join("".join(node.text or "" for node in line.iter(_a + "t")) for line in body.iter(_a + "p")).strip()


def _write_lines(body: etree._Element, text: str) -> None:
    for line in body.findall(_a + "p"):
        body.remove(line)
    for value in text.split("\n"):
        run = etree.SubElement(etree.SubElement(body, _a + "p"), _a + "r")
        etree.SubElement(run, _a + "rPr", lang="en-US", sz="1200")
        etree.SubElement(run, _a + "t").text = value


def write_notes(data: bytes, slide: int, text: str) -> bytes:
    if len(text) > 5000 or not all(char.isprintable() or char in "\n\t" for char in text):
        raise ValueError
    parts = unpack(data)
    owner = f"ppt/slides/slide{slide + 1}.xml"
    if owner not in parts:
        raise ValueError
    path = _notes_path(parts, slide)
    root = tree(parts[path]) if path in parts else None
    body = _notes_body(root) if root is not None else None
    if body is None:
        path = path or f"ppt/notesSlides/notesSlide{slide + 1}.xml"
        fresh = path not in parts
        root = etree.fromstring(
            f'<p:notes {_SPACES}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr/><p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>'
            '<p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp><p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr>'
            '<a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody>'
            "<a:bodyPr/><a:lstStyle/></p:txBody></p:sp></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>")
        body = _notes_body(root)
        if fresh:
            kind = "application/vnd.openxmlformats-officedocument.presentationml."
            top = _notes_master(parts, kind)
            declare(parts, path, kind + "notesSlide+xml")
            relate(parts, owner, "notesSlide", "../notesSlides/" + path.rsplit("/", 1)[1])
            relate(parts, path, "slide", "../slides/" + owner.rsplit("/", 1)[1])
            relate(parts, path, "notesMaster", "../notesMasters/" + top.rsplit("/", 1)[1])
    _write_lines(body, text)
    parts[path] = text_of(root)
    return package(parts)


def _notes_master(parts: dict[str, bytes], kind: str) -> str:
    found = [name for name in parts if re.fullmatch(r"ppt/notesMasters/notesMaster\d+\.xml", name)]
    if found:
        return found[0]
    path, look = "ppt/notesMasters/notesMaster1.xml", "ppt/theme/theme99.xml"
    parts[look] = parts["ppt/theme/theme1.xml"]
    parts[path] = (
        f'<p:notesMaster {_SPACES}><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/><p:sp><p:nvSpPr>'
        '<p:cNvPr id="2" name="Slide"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr>'
        '<p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="1143000"/>'
        '<a:ext cx="5486400" cy="3086100"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp><p:sp>'
        '<p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" '
        'sz="quarter" idx="3"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" '
        'cy="3600450"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/>'
        '<a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" '
        'tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
        'accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>').encode()
    declare(parts, path, kind + "notesMaster+xml")
    declare(parts, look, "application/vnd.openxmlformats-officedocument.theme+xml")
    relate(parts, path, "theme", "../theme/theme99.xml")
    key = relate(parts, "ppt/presentation.xml", "notesMaster", "notesMasters/notesMaster1.xml")
    book = parts["ppt/presentation.xml"].decode()
    entry = f'<p:notesMasterIdLst><p:notesMasterId r:id="{key}"/></p:notesMasterIdLst>'
    parts["ppt/presentation.xml"] = book.replace("</p:sldMasterIdLst>", "</p:sldMasterIdLst>" + entry, 1).encode()
    return path


def timing(data: bytes, slide: int | None, seconds: int) -> bytes:
    """After how many seconds the next slide follows by itself. 0 waits for a click."""
    if not 0 <= seconds <= 600:
        raise ValueError

    def change(xml: str) -> str:
        head, tail = _tail(xml)

        def mark(match: re.Match[str]) -> str:
            tag = re.sub(r'\sadv(?:Tm|Click)="[^"]*"', "", match[0])
            extra = f' advTm="{seconds * 1000}"' if seconds else ""
            return tag[:-2] + extra + "/>" if tag.endswith("/>") else tag[:-1] + extra + ">"

        tail, count = re.subn(r"<p:transition\b[^>]*>", mark, tail)
        if not count and seconds:
            tail = _before(tail, ("<p:timing", "<p:extLst"), f'<p:transition advTm="{seconds * 1000}"/>')
        return head + tail

    return _edit(data, lambda name: _slide_name(name, slide), change)


def seconds_of(xml: str) -> int:
    match = re.search(r'<p:transition\b[^>]*\badvTm="(\d{1,7})"', xml)
    return round(int(match[1]) / 1000) if match else 0


def read_sections(data: bytes) -> list[str]:
    """For each slide the name of the section it begins, or an empty text."""
    root = tree(unpack(data)["ppt/presentation.xml"])
    order = [item.get("id") for item in root.iter(_p + "sldId")]
    names = [""] * len(order)
    for part in root.iter(f"{{{P14}}}section"):
        first = next((item.get("id") for item in part.iter(f"{{{P14}}}sldId")), None)
        if first in order:
            names[order.index(first)] = str(part.get("name", ""))[:40]
    return names


def write_sections(data: bytes, names: list[str]) -> bytes:
    """The engine leaves sections out of a PPTX, so they are added to the finished file."""
    if not any(names):
        return data
    parts = unpack(data)
    root = tree(parts["ppt/presentation.xml"])
    order = [item.get("id") for item in root.iter(_p + "sldId")]
    names = (names + [""] * len(order))[:len(order)]
    names[0] = names[0] or "Start"
    outer = root.find(_p + "extLst")
    if outer is None:
        outer = etree.SubElement(root, _p + "extLst")
    for old in list(outer):
        if old.find(f"{{{P14}}}sectionLst") is not None:
            outer.remove(old)
    holder = etree.SubElement(outer, _p + "ext", uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}")
    listed = etree.SubElement(holder, f"{{{P14}}}sectionLst", nsmap={"p14": P14})
    slides: etree._Element | None = None
    for number, (key, name) in enumerate(zip(order, names, strict=True), 1):
        if name:
            section = etree.SubElement(listed, f"{{{P14}}}section", name=name,
                                       id=f"{{00000000-0000-4000-8000-{number:012d}}}")
            slides = etree.SubElement(section, f"{{{P14}}}sldIdLst")
        if slides is not None:
            etree.SubElement(slides, f"{{{P14}}}sldId", id=str(key))
    parts["ppt/presentation.xml"] = text_of(root)
    return package(parts)


# ---- Sound and video ----------------------------------------------------------------------------------------------------


def media_type(name: str, content: bytes) -> tuple[str, str]:
    """The extension and type of a recording, if its first bytes agree with its name."""
    extension = "." + name.rsplit(".", 1)[-1].lower()
    kind = VIDEO.get(extension) or AUDIO.get(extension)
    looks = {".wav": content[:4] == b"RIFF" and content[8:12] == b"WAVE",
             ".mp3": content[:3] == b"ID3" or content[:1] == b"\xff" and len(content) > 1 and content[1] & 0xE0 == 0xE0}
    if kind is None or not looks.get(extension, content[4:8] == b"ftyp") or not 0 < len(content) <= MEDIA_LIMIT:
        raise ValueError("not a supported recording")
    return extension, kind


def _poster(video: bool) -> bytes:
    from PIL import Image, ImageDraw

    size = (640, 360) if video else (240, 240)
    picture = Image.new("RGB", size, "#243450")
    pen = ImageDraw.Draw(picture)
    x, y = size[0] // 2, size[1] // 2
    pen.ellipse((x - 60, y - 60, x + 60, y + 60), fill="#FFFFFF")
    pen.polygon([(x - 20, y - 32), (x - 20, y + 32), (x + 36, y)], fill="#2048B0")
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def add_media(data: bytes, slide: int, name: str, content: bytes) -> bytes:
    extension, kind = media_type(name, content)
    video = extension in VIDEO
    parts = unpack(data)
    owner = f"ppt/slides/slide{slide + 1}.xml"
    if owner not in parts:
        raise ValueError
    number = sum(part.startswith("ppt/media/") for part in parts) + 1
    while f"ppt/media/recording{number}{extension}" in parts:
        number += 1
    path, cover = f"ppt/media/recording{number}{extension}", f"ppt/media/recording{number}.png"
    parts[path], parts[cover] = content, _poster(video)
    declare_extension(parts, extension[1:], kind)
    declare_extension(parts, "png", "image/png")
    old = relate(parts, owner, "video" if video else "audio", "../media/" + path.rsplit("/", 1)[1])
    new = relate(parts, owner, "http://schemas.microsoft.com/office/2007/relationships/media",
                 "../media/" + path.rsplit("/", 1)[1])
    picture = relate(parts, owner, "image", "../media/" + cover.rsplit("/", 1)[1])
    xml = parts[owner].decode()
    wide, high = _page(parts)
    across, down = (wide // 2, wide * 9 // 32) if video else (900000, 900000)
    tag = "videoFile" if video else "audioFile"
    shape = (
        f'<p:pic {_SPACES}><p:nvPicPr><p:cNvPr id="{_next(xml)}" name="Recording {number}"><a:hlinkClick r:id="" '
        'action="ppaction://media"/></p:cNvPr><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr>'
        f'<a:{tag} r:link="{old}"/><p:extLst><p:ext uri="{{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}}"><p14:media '
        f'xmlns:p14="{P14}" r:embed="{new}"/></p:ext></p:extLst></p:nvPr></p:nvPicPr><p:blipFill><a:blip r:embed="{picture}"/>'
        f'<a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="{(wide - across) // 2}" '
        f'y="{(high - down) // 2}"/><a:ext cx="{across}" cy="{down}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        "</p:spPr></p:pic>")
    parts[owner] = _add(xml, shape).encode()
    return package(parts)


def recordings(parts: dict[str, bytes], slide: int) -> list[str]:
    """The sound and video files of a slide, in the order of its list of parts."""
    rels = f"ppt/slides/_rels/slide{slide + 1}.xml.rels"
    found = []
    for item in tree(parts[rels]) if rels in parts else []:
        target = "ppt/media/" + item.get("Target", "").rsplit("/", 1)[-1]
        ending = "." + target.rsplit(".", 1)[-1].lower()
        if item.get("Type", "").endswith(("/video", "/audio", "/media")) and target in parts and target not in found and (
                ending in VIDEO or ending in AUDIO):
            found.append(target)
    return found
