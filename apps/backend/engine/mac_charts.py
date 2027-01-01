"""Charts written into files the bundled engine has just exported: from the chosen cells, or from a small typed table."""
# ruff: noqa: E501 - XML fragments and tables read better on one line

from __future__ import annotations

import re

from lxml import etree

from engine.mac_rewrite import package, unpack
from engine.mac_sheets import (
    R,
    Sheet,
    _sheet_title,
    declare,
    free_number,
    letters,
    named,
    relate,
    text_of,
    tree,
)

C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
X = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
KINDS = ("column", "bar", "line", "pie", "area", "scatter")
PALETTES = (("2048B0", "187954", "B55508", "7437A1", "AD2525", "5B6B8C"), ("17365D", "4F81BD", "95B3D7", "B8CCE4", "376092", "8DB3E2"),
            ("1B7F4B", "6BBF59", "C6D93B", "F2C230", "E88D14", "8A5A2B"), ("4A4A4A", "8C8C8C", "BFBFBF", "6E6E6E", "A6A6A6", "D9D9D9"))
_CONTENT = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
_c, _a = f"{{{C}}}", f"{{{A}}}"
Series = tuple[str, str, str, list[float | None]]  # name, its cell, the cells of the values, the values


def _val(parent: etree._Element, name: str, value: str) -> etree._Element:
    return etree.SubElement(parent, _c + name, val=value)


def _title(parent: etree._Element, text: str) -> None:
    body = etree.SubElement(etree.SubElement(etree.SubElement(parent, _c + "title"), _c + "tx"), _c + "rich")
    etree.SubElement(body, _a + "bodyPr")
    run = etree.SubElement(etree.SubElement(body, _a + "p"), _a + "r")
    etree.SubElement(run, _a + "rPr", lang="en-US", sz="1400", b="1")
    etree.SubElement(run, _a + "t").text = text
    _val(parent[-1], "overlay", "0")


def _texts(parent: etree._Element, ref: str, values: list[str]) -> None:
    holder = etree.SubElement(parent, _c + "strRef")
    etree.SubElement(holder, _c + "f").text = ref
    cache = etree.SubElement(holder, _c + "strCache")
    _val(cache, "ptCount", str(len(values)))
    for index, value in enumerate(values):
        etree.SubElement(etree.SubElement(cache, _c + "pt", idx=str(index)), _c + "v").text = value


def _numbers(parent: etree._Element, ref: str, values: list[float | None]) -> None:
    holder = etree.SubElement(parent, _c + "numRef")
    etree.SubElement(holder, _c + "f").text = ref
    cache = etree.SubElement(holder, _c + "numCache")
    etree.SubElement(cache, _c + "formatCode").text = "General"
    _val(cache, "ptCount", str(len(values)))
    for index, value in enumerate(values):
        if value is not None:
            etree.SubElement(etree.SubElement(cache, _c + "pt", idx=str(index)), _c + "v").text = f"{value:.15g}"


def _paint(parent: etree._Element, colour: str, line: bool) -> None:
    look = etree.SubElement(parent, _c + "spPr")
    where = etree.SubElement(look, _a + "ln", w="28575") if line else look
    etree.SubElement(etree.SubElement(where, _a + "solidFill"), _a + "srgbClr", val=colour)


def draw(kind: str, series: list[Series], labels: list[str], label_ref: str, title: str, legend: bool, numbers: bool,
         palette: int) -> bytes:
    colours = PALETTES[palette]
    root = etree.Element(_c + "chartSpace", nsmap={"c": C, "a": A, "r": R})
    chart = etree.SubElement(root, _c + "chart")
    if title:
        _title(chart, title)
    _val(chart, "autoTitleDeleted", "0" if title else "1")
    plot = etree.SubElement(chart, _c + "plotArea")
    etree.SubElement(plot, _c + "layout")
    body = etree.SubElement(plot, _c + {"column": "barChart", "bar": "barChart"}.get(kind, kind + "Chart"))
    if kind in ("column", "bar"):
        _val(body, "barDir", "col" if kind == "column" else "bar")
    if kind == "scatter":
        _val(body, "scatterStyle", "lineMarker")
    elif kind != "pie":
        _val(body, "grouping", "clustered" if kind in ("column", "bar") else "standard")
    _val(body, "varyColors", "1" if kind == "pie" else "0")
    if kind == "pie":
        series = series[:1]
    for index, (name, name_ref, ref, values) in enumerate(series):
        item = etree.SubElement(body, _c + "ser")
        _val(item, "idx", str(index))
        _val(item, "order", str(index))
        _texts(etree.SubElement(item, _c + "tx"), name_ref, [name])
        if kind != "pie":
            _paint(item, colours[index % 6], kind in ("line", "scatter"))
        if kind in ("line", "scatter"):
            _val(etree.SubElement(item, _c + "marker"), "symbol", "circle")
        if kind == "pie":
            for point in range(min(len(values), 60)):
                spot = etree.SubElement(item, _c + "dPt")
                _val(spot, "idx", str(point))
                _paint(spot, colours[point % 6], False)
        shown = etree.SubElement(item, _c + "dLbls")
        for flag in ("showLegendKey", "showVal", "showCatName", "showSerName", "showPercent", "showBubbleSize"):
            _val(shown, flag, "1" if numbers and flag == "showVal" else "0")
        if kind == "scatter":
            along = etree.SubElement(item, _c + "xVal")
            try:
                _numbers(along, label_ref, [float(label) for label in labels])
            except ValueError:
                _texts(along, label_ref, labels)
            _numbers(etree.SubElement(item, _c + "yVal"), ref, values)
            _val(item, "smooth", "0")
            continue
        _texts(etree.SubElement(item, _c + "cat"), label_ref, labels)
        _numbers(etree.SubElement(item, _c + "val"), ref, values)
        if kind == "line":
            _val(item, "smooth", "0")
    if kind in ("column", "bar"):
        _val(body, "gapWidth", "80")
    if kind == "line":
        _val(body, "marker", "1")
    if kind == "pie":
        _val(body, "firstSliceAng", "0")
    else:
        for axis in ("111", "222"):
            _val(body, "axId", axis)
        first = "valAx" if kind == "scatter" else "catAx"
        sides = ("l", "b") if kind == "bar" else ("b", "l")
        for name, key, other, side in ((first, "111", "222", sides[0]), ("valAx", "222", "111", sides[1])):
            axis_ = etree.SubElement(plot, _c + name)
            _val(axis_, "axId", key)
            _val(etree.SubElement(axis_, _c + "scaling"), "orientation", "minMax")
            _val(axis_, "delete", "0")
            _val(axis_, "axPos", side)
            if key == "222":
                etree.SubElement(axis_, _c + "majorGridlines")
            etree.SubElement(axis_, _c + "numFmt", formatCode="General", sourceLinked="0")
            for tick, value in (("majorTickMark", "out"), ("minorTickMark", "none"), ("tickLblPos", "nextTo")):
                _val(axis_, tick, value)
            _val(axis_, "crossAx", other)
            _val(axis_, "crosses", "autoZero")
    if legend:
        side_ = etree.SubElement(chart, _c + "legend")
        _val(side_, "legendPos", "r")
        _val(side_, "overlay", "0")
    _val(chart, "plotVisOnly", "1")
    _val(chart, "dispBlanksAs", "gap")
    return text_of(root)


def _checked(kind: int, palette: int, title: str) -> str:
    if not 0 <= kind < len(KINDS) or not 0 <= palette < len(PALETTES) or len(title) > 80 or not title.isprintable():
        raise ValueError
    return KINDS[kind]


def in_sheet(data: bytes, number: int, chosen: str, kind: int, palette: int, flags: int, title: str) -> bytes:
    """A chart of the chosen cells, to the right of the data. The first row and column may hold the names."""
    name = _checked(kind, palette, title)
    sheet = Sheet(data, number)
    top, left, bottom, right = sheet.limit(chosen)
    if bottom - top > 2000 or right - left > 20:
        raise ValueError("too much for one chart")
    heads = any(sheet.value((top, column)) and sheet.number_at((top, column)) is None for column in range(left, right + 1))
    first = top + 1 if heads else top
    named_rows = right > left and (name == "scatter" or any(
        sheet.value((row, left)) and sheet.number_at((row, left)) is None for row in range(first, bottom + 1)))
    begin = left + 1 if named_rows else left
    page = "'" + _sheet_title(sheet).replace("'", "''") + "'!"

    def ref(top_: int, column: int, bottom_: int) -> str:
        return f"{page}${letters(column)}${top_}:${letters(column)}${bottom_}"

    rows = range(first, bottom + 1)
    series: list[Series] = []
    for column in range(begin, right + 1):
        values = [sheet.number_at((row, column)) for row in rows]
        if any(value is not None for value in values):
            series.append((sheet.value((top, column)) if heads else f"Series {len(series) + 1}",
                           f"{page}${letters(column)}${top}", ref(first, column, bottom), values))
    if not series:
        raise ValueError("no numbers")
    labels = [sheet.value((row, left)) if named_rows else str(index) for index, row in enumerate(rows, 1)]
    parts = sheet.parts
    path = f"xl/charts/chart{free_number(parts, r'xl/charts/chart([0-9]+)[.]xml')}.xml"
    parts[path] = draw(name, series, labels, ref(first, left, bottom), title, bool(flags & 1), bool(flags & 2), palette)
    declare(parts, path, _CONTENT)
    holder = sheet.root.find("{*}drawing")
    if holder is None:
        drawing = f"xl/drawings/drawing{free_number(parts, r'xl/drawings/drawing([0-9]+)[.]xml')}.xml"
        board = etree.Element(f"{{{X}}}wsDr", nsmap={"xdr": X, "a": A})
        declare(parts, drawing, "application/vnd.openxmlformats-officedocument.drawing+xml")
        key = relate(parts, sheet.path, "drawing", "../drawings/" + drawing.rsplit("/", 1)[1])
        link = etree.Element("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}drawing")
        link.set(f"{{{R}}}id", key)
        sheet.add(link)
    else:
        folder, _, own = sheet.path.rpartition("/")
        targets = {item.get("Id"): item.get("Target") for item in tree(parts[f"{folder}/_rels/{own}.rels"])}
        drawing = "xl/drawings/" + targets[holder.get(f"{{{R}}}id")].rsplit("/", 1)[1]
        board = tree(parts[drawing])
    count = len(board.findall("{*}twoCellAnchor")) + len(board.findall("{*}oneCellAnchor"))
    link_id = relate(parts, drawing, "chart", "../charts/" + path.rsplit("/", 1)[1])
    column_, row_ = right + 1, top - 1 + count * 17
    corner = "".join(
        f"<xdr:{side}><xdr:col>{column}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row}</xdr:row><xdr:rowOff>0"
        f"</xdr:rowOff></xdr:{side}>" for side, column, row in (("from", column_, row_), ("to", column_ + 5, row_ + 16)))
    board.append(etree.fromstring(
        f'<xdr:twoCellAnchor xmlns:xdr="{X}" xmlns:a="{A}">{corner}<xdr:graphicFrame macro=""><xdr:nvGraphicFramePr>'
        f'<xdr:cNvPr id="{count + 2}" name="Chart {count + 1}"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm>'
        '<a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic>'
        f'<a:graphicData uri="{C}"><c:chart xmlns:c="{C}" xmlns:r="{R}" r:id="{link_id}"/></a:graphicData></a:graphic>'
        "</xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>"))
    parts[drawing] = text_of(board)
    return sheet.save()


def table(text: str) -> tuple[list[str], list[tuple[str, list[float | None]]]]:
    """A typed or pasted table: names of the series in the first line, then a label and its numbers in each line."""
    lines = [line for line in text.replace("\r", "").split("\n") if line.strip()]
    mark = "\t" if lines and "\t" in lines[0] else ","
    rows = [[cell.strip() for cell in line.split(mark)] for line in lines]
    if not 2 <= len(rows) <= 41 or not 2 <= len(rows[0]) <= 7 or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("table")
    if any(len(cell) > 60 or not cell.isprintable() for row in rows for cell in row):
        raise ValueError
    for row in rows[1:]:
        if not all(re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,6})?|", cell) for cell in row[1:]):
            raise ValueError("numbers")
    series = [(rows[0][column] or f"Series {column}", [float(row[column]) if row[column] else None for row in rows[1:]])
              for column in range(1, len(rows[0]))]
    return [row[0] for row in rows[1:]], series


def in_slide(data: bytes, slide: int, text: str, kind: int, palette: int, flags: int, title: str) -> bytes:
    name = _checked(kind, palette, title)
    labels, typed = table(text)
    parts = unpack(data)
    owner = f"ppt/slides/slide{slide + 1}.xml"
    if owner not in parts:
        raise ValueError
    last = len(labels) + 1
    series: list[Series] = [
        (head, f"Sheet1!${letters(index)}$1", f"Sheet1!${letters(index)}$2:${letters(index)}${last}", values)
        for index, (head, values) in enumerate(typed, 2)]
    path = f"ppt/charts/chart{free_number(parts, r'ppt/charts/chart([0-9]+)[.]xml')}.xml"
    parts[path] = draw(name, series, labels, f"Sheet1!$A$2:$A${last}", title, bool(flags & 1), bool(flags & 2), palette)
    declare(parts, path, _CONTENT)
    key = relate(parts, owner, "chart", "../charts/" + path.rsplit("/", 1)[1])
    xml = parts[owner].decode()
    used = max(map(int, re.findall(r'<p:cNvPr\b[^>]*\bid="(\d{1,9})"', xml)), default=1) + 1
    frame = (
        f'<p:graphicFrame xmlns:a="{A}" xmlns:r="{R}"><p:nvGraphicFramePr><p:cNvPr id="{used}" name="Chart {used}"/>'
        '<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="1260000" y="1500000"/>'
        f'<a:ext cx="7560000" cy="3780000"/></p:xfrm><a:graphic><a:graphicData uri="{C}"><c:chart xmlns:c="{C}" '
        f'r:id="{key}"/></a:graphicData></a:graphic></p:graphicFrame>')
    at = xml.rfind("</p:spTree>")
    if at < 0:
        raise ValueError
    parts[owner] = (xml[:at] + frame + xml[at:]).encode()
    return package(parts)


__all__ = ["KINDS", "PALETTES", "in_sheet", "in_slide", "named", "table"]
