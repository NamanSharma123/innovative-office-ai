"""Worksheet tools for files the bundled engine has just exported: rules, lists, protection, pivots and filled columns.

Every value from the user is checked and then written through the XML library, never as markup. Only for the engine's own
exports; never call this with a file the user picked.
"""
# ruff: noqa: E501 - XML fragments and tables read better on one line

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from lxml import etree

from engine.mac_rewrite import package, unpack

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_N = f"{{{M}}}"
_ORDER = ("sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData", "sheetCalcPr", "sheetProtection",
          "protectedRanges", "scenarios", "autoFilter", "sortState", "dataConsolidate", "customSheetViews", "mergeCells",
          "phoneticPr", "conditionalFormatting", "dataValidations", "hyperlinks", "printOptions", "pageMargins",
          "pageSetup", "headerFooter", "rowBreaks", "colBreaks", "customProperties", "cellWatches", "ignoredErrors",
          "smartTags", "drawing", "legacyDrawing")
Cell = tuple[int, int]
RULES = ("greater", "less", "equal", "contains", "duplicates", "scale", "bars")
TESTS = ("equal", "not", "greater", "less", "contains", "begins")
TOTALS = ("sum", "count", "average", "max", "min")
DELIMITERS = (",", " ", ";", "-", "/")


def tree(content: bytes) -> etree._Element:
    return etree.fromstring(content, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))


def text_of(root: etree._Element) -> bytes:
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True))


def letters(column: int) -> str:
    name = ""
    while column:
        column, rest = divmod(column - 1, 26)
        name = chr(65 + rest) + name
    return name


def place(name: str) -> Cell:
    match = re.fullmatch(r"\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})", name)
    if not match:
        raise ValueError
    column = 0
    for letter in match[1]:
        column = column * 26 + ord(letter) - 64
    if column > 1024 or int(match[2]) > 1048576:
        raise ValueError
    return int(match[2]), column


def area(name: str) -> tuple[int, int, int, int]:
    """First row, first column, last row, last column."""
    first, _, last = name.partition(":")
    (top, left), (bottom, right) = place(first), place(last or first)
    return min(top, bottom), min(left, right), max(top, bottom), max(left, right)


def named(box: tuple[int, int, int, int]) -> str:
    top, left, bottom, right = box
    return f"{letters(left)}{top}:{letters(right)}{bottom}"


class Sheet:
    """One worksheet of an exported workbook, with its shared texts."""

    def __init__(self, data: bytes, number: int):
        self.parts = unpack(data)
        self.path = f"xl/worksheets/sheet{number + 1}.xml"
        if self.path not in self.parts or not 0 <= number < 30:
            raise ValueError
        self.number = number
        self.root = tree(self.parts[self.path])
        self.shared = [
            "".join(node.text or "" for node in item.iter(_N + "t"))
            for item in tree(self.parts["xl/sharedStrings.xml"]).iter(_N + "si")
        ] if "xl/sharedStrings.xml" in self.parts else []
        self.cells: dict[Cell, etree._Element] = {}
        for item in self.root.iter(_N + "c"):
            self.cells[place(item.get("r", ""))] = item

    def value(self, at: Cell) -> str:
        item = self.cells.get(at)
        if item is None:
            return ""
        if item.get("t") == "inlineStr":
            return "".join(node.text or "" for node in item.iter(_N + "t"))
        raw = item.findtext(_N + "v") or ""
        return self.shared[int(raw)] if item.get("t") == "s" and raw.isdigit() else raw

    def number_at(self, at: Cell) -> float | None:
        item = self.cells.get(at)
        if item is None or item.get("t", "n") != "n":
            return None
        raw = item.findtext(_N + "v")
        return float(raw) if raw else None

    def has_formula(self, box: tuple[int, int, int, int]) -> bool:
        top, left, bottom, right = box
        return any(top <= row <= bottom and left <= column <= right and item.find(_N + "f") is not None
                   for (row, column), item in self.cells.items())

    def used(self) -> tuple[int, int]:
        filled = [at for at in self.cells if self.value(at)]
        return max((row for row, _ in filled), default=0), max((column for _, column in filled), default=0)

    def limit(self, name: str) -> tuple[int, int, int, int]:
        """The chosen range without the empty rows and columns after the last value. At least two rows."""
        top, left, bottom, right = area(name)
        last_row, last_column = self.used()
        if top == bottom and left == right:
            # One cell stands for the block of filled cells around it, as in other spreadsheets.
            top, left, bottom, right = self.block((top, left))
        box = top, left, min(bottom, last_row), min(right, last_column)
        if box[2] <= top or box[3] < left or (box[2] - top) * (box[3] - left + 1) > 200000:
            raise ValueError("choose the cells first")
        return box

    def block(self, at: Cell) -> tuple[int, int, int, int]:
        top, left = bottom, right = at
        for _ in range(2000):
            grown = (top, left, bottom, right)
            if top > 1 and any(self.value((top - 1, c)) for c in range(left, right + 1)):
                top -= 1
            if any(self.value((bottom + 1, c)) for c in range(left, right + 1)):
                bottom += 1
            if left > 1 and any(self.value((r, left - 1)) for r in range(top, bottom + 1)):
                left -= 1
            if any(self.value((r, right + 1)) for r in range(top, bottom + 1)):
                right += 1
            if grown == (top, left, bottom, right):
                break
        return top, left, bottom, right

    def put(self, at: Cell, value: str) -> None:
        """A number only when it is written the way a number is; 007 and long codes stay text."""
        item = self.cells.get(at)
        if item is None:
            item = self._new(at)
        for child in list(item):
            item.remove(child)
        item.attrib.pop("t", None)
        if re.fullmatch(r"-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,10})?", value):
            etree.SubElement(item, _N + "v").text = value
        elif value:
            item.set("t", "inlineStr")
            node = etree.SubElement(etree.SubElement(item, _N + "is"), _N + "t")
            node.text = value
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

    def row(self, number: int) -> etree._Element:
        table = self.root.find(_N + "sheetData")
        after = 0
        for index, item in enumerate(table):
            if int(item.get("r")) == number:
                return item
            if int(item.get("r")) < number:
                after = index + 1
        made = etree.Element(_N + "row", r=str(number))
        table.insert(after, made)
        return made

    def _new(self, at: Cell) -> etree._Element:
        row = self.row(at[0])
        after = sum(place(item.get("r"))[1] < at[1] for item in row)
        made = etree.Element(_N + "c", r=letters(at[1]) + str(at[0]))
        row.insert(after, made)
        self.cells[at] = made
        return made

    def add(self, item: etree._Element) -> None:
        """Puts the element where the file format asks for it."""
        rank = _ORDER.index(etree.QName(item).localname)
        after = 0
        for index, other in enumerate(self.root):
            name = etree.QName(other).localname
            if name in _ORDER and _ORDER.index(name) <= rank:
                after = index + 1
        self.root.insert(after, item)

    def drop(self, name: str) -> None:
        for item in self.root.findall(_N + name):
            self.root.remove(item)

    @property
    def protected(self) -> bool:
        return self.root.find(_N + "sheetProtection") is not None

    def save(self) -> bytes:
        self.parts[self.path] = text_of(self.root)
        return package(self.parts)


def is_protected(data: bytes, number: int) -> bool:
    return Sheet(data, number).protected


def protect(data: bytes, number: int, on: int) -> bytes:
    """Stops changes by mistake. There is no password, so this keeps nobody out."""
    sheet = Sheet(data, number)
    sheet.drop("sheetProtection")
    if on:
        sheet.add(etree.Element(_N + "sheetProtection", sheet="1", objects="1", scenarios="1"))
    return sheet.save()


def _look(sheet: Sheet, colour: str, ink: str) -> str:
    """A new entry in the list of looks that rules refer to by number."""
    styles = tree(sheet.parts["xl/styles.xml"])
    looks = styles.find(_N + "dxfs")
    if looks is None:
        looks = etree.Element(_N + "dxfs")
        before = [item for item in styles if etree.QName(item).localname in ("tableStyles", "colors", "extLst")]
        if before:
            before[0].addprevious(looks)
        else:
            styles.append(looks)
    look = etree.SubElement(looks, _N + "dxf")
    etree.SubElement(etree.SubElement(look, _N + "font"), _N + "color", rgb="FF" + ink)
    fill = etree.SubElement(etree.SubElement(look, _N + "fill"), _N + "patternFill", patternType="solid")
    etree.SubElement(fill, _N + "fgColor", rgb="FF" + colour)
    etree.SubElement(fill, _N + "bgColor", rgb="FF" + colour)
    looks.set("count", str(len(looks)))
    sheet.parts["xl/styles.xml"] = text_of(styles)
    return str(len(looks) - 1)


def _literal(value: str) -> str:
    if re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,10})?", value):
        return value
    return '"' + value.replace('"', '""') + '"'


def rule(data: bytes, number: int, chosen: str, choice: int, value: str) -> bytes:
    """Colours the chosen cells by what they hold. Choice -1 removes the rules of the worksheet."""
    sheet = Sheet(data, number)
    if choice == len(RULES):
        sheet.drop("conditionalFormatting")
        return sheet.save()
    name, value = RULES[choice], value.strip()
    box = sheet.limit(chosen)
    if choice < 4 and (not value or len(value) > 60):
        raise ValueError
    rank = str(sum(1 for _ in sheet.root.iter(_N + "cfRule")) + 1)
    outer = etree.Element(_N + "conditionalFormatting", sqref=named(box))
    kinds = {"contains": "containsText", "duplicates": "duplicateValues", "scale": "colorScale", "bars": "dataBar"}
    item = etree.SubElement(outer, _N + "cfRule", type=kinds.get(name, "cellIs"), priority=rank)
    first = f"{letters(box[1])}{box[0]}"
    if name in ("greater", "less", "equal"):
        item.set("operator", {"greater": "greaterThan", "less": "lessThan", "equal": "equal"}[name])
        etree.SubElement(item, _N + "formula").text = _literal(value)
    if name == "contains":
        item.set("operator", "containsText")
        item.set("text", value)
        etree.SubElement(item, _N + "formula").text = f"NOT(ISERROR(SEARCH({_literal(value)},{first})))"
    if name in ("scale", "bars"):
        inner = etree.SubElement(item, _N + kinds[name])
        for kind in ("min", "max"):
            etree.SubElement(inner, _N + "cfvo", type=kind)
        for colour in ("FFFFFFFF", "FF63BE7B") if name == "scale" else ("FF638EC6",):
            etree.SubElement(inner, _N + "color", rgb=colour)
    else:
        item.set("dxfId", _look(sheet, *(("C6EFCE", "006100") if name == "greater" else ("FFC7CE", "9C0006"))))
    sheet.add(outer)
    return sheet.save()


def validation(data: bytes, number: int, chosen: str, kind: int, value: str) -> bytes:
    """What may be entered in the chosen cells: 0 anything, 1 one of a list, 2 a whole number between two, 3 a date."""
    sheet = Sheet(data, number)
    top, left, bottom, right = area(chosen)
    if (bottom - top + 1) * (right - left + 1) > 100000:
        raise ValueError
    listed = sheet.root.find(_N + "dataValidations")
    if listed is None:
        listed = etree.Element(_N + "dataValidations")
        sheet.add(listed)
    ref = named((top, left, bottom, right))
    for item in list(listed):
        if item.get("sqref") in (ref, chosen):
            listed.remove(item)
    if kind:
        item = etree.SubElement(listed, _N + "dataValidation", type={1: "list", 2: "whole", 3: "date"}[kind],
                                allowBlank="1", showErrorMessage="1", sqref=ref, errorTitle="Not allowed here",
                                error="Choose or type an allowed value.")
        if kind == 1:
            choices = [part.strip() for part in value.split(",") if part.strip()]
            joined = ",".join(choices)
            if not 1 <= len(choices) <= 40 or len(joined) > 250 or '"' in joined:
                raise ValueError
            etree.SubElement(item, _N + "formula1").text = f'"{joined}"'
        else:
            item.set("operator", "between")
            pattern = r"-?[0-9]{1,9}" if kind == 2 else r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
            bounds = [part.strip() for part in value.split(",")]
            if len(bounds) != 2 or not all(re.fullmatch(pattern, bound) for bound in bounds):
                raise ValueError
            for name, bound in zip(("formula1", "formula2"), bounds, strict=True):
                etree.SubElement(item, _N + name).text = bound if kind == 2 else str(_day(bound))
    if len(listed):
        listed.set("count", str(len(listed)))
    else:
        sheet.root.remove(listed)
    return sheet.save()


def _day(text: str) -> int:
    from datetime import date

    return (date.fromisoformat(text) - date(1899, 12, 30)).days


def choices(data: bytes, number: int, cell: str) -> list[str]:
    """The entries of the list that belongs to this cell."""
    sheet = Sheet(data, number)
    row, column = area(cell)[:2]
    for item in sheet.root.iter(_N + "dataValidation"):
        if item.get("type") != "list":
            continue
        for ref in item.get("sqref", "").split():
            top, left, bottom, right = area(ref)
            formula = item.findtext(_N + "formula1") or ""
            if top <= row <= bottom and left <= column <= right and re.fullmatch('"[^"]*"', formula):
                return [part.strip() for part in formula[1:-1].split(",")][:40]
    return []


Guards = tuple[set[int], list[tuple[int, tuple[int, int, int, int], str, str, str]]]


def guards(data: bytes) -> Guards:
    """The protected worksheets, and the rules for what may be entered in which cells."""
    protected, rules = set(), []
    parts = unpack(data)
    total = sum(re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name) is not None for name in parts)
    if not any(b"<sheetProtection" in content or b"<dataValidation" in content for name, content in parts.items()
               if name.startswith("xl/worksheets/")):
        return protected, rules
    for number in range(total):
        sheet = Sheet(data, number)
        if sheet.protected:
            protected.add(number)
        for item in sheet.root.iter(_N + "dataValidation"):
            for part in item.get("sqref", "").split():
                rules.append((number, area(part), item.get("type", ""), item.findtext(_N + "formula1") or "",
                              item.findtext(_N + "formula2") or ""))
    return protected, rules


def allowed(rules: list[tuple[int, tuple[int, int, int, int], str, str, str]], number: int, cell: str, text: str) -> bool:
    """Whether typed values, from this cell on, are ones the rules accept. An empty cell always is."""
    top, left = area(cell)[:2]
    for row, line in enumerate(text.split("\n"), top):
        for column, value in enumerate(line.split("\t"), left):
            for sheet, box, kind, low, high in rules:
                here = sheet == number and box[0] <= row <= box[2] and box[1] <= column <= box[3]
                if here and value.strip() and not _fits(kind, low, high, value.strip()):
                    return False
    return True


def _fits(kind: str, low: str, high: str, value: str) -> bool:
    if kind == "list" and low.startswith('"'):
        return value.casefold() in [item.strip().casefold() for item in low.strip('"').split(",")]
    try:
        if kind == "whole":
            return int(low) <= int(value) <= int(high)
        if kind == "date":
            return int(low) <= _day(value) <= int(high)
    except ValueError:
        return False
    return True


def without_duplicates(data: bytes, number: int, chosen: str) -> tuple[bytes, int]:
    """Keeps the first of equal rows and moves the others up. Values, types and looks travel together."""
    sheet = Sheet(data, number)
    top, left, bottom, right = box = sheet.limit(chosen)
    if sheet.has_formula(box):
        raise ValueError("formulas")
    seen: set[tuple[str, ...]] = set()
    kept: list[list[etree._Element | None]] = []
    for row in range(top, bottom + 1):
        key = tuple(sheet.value((row, column)).strip().casefold() for column in range(left, right + 1))
        if key in seen:
            continue
        seen.add(key)
        kept.append([sheet.cells.get((row, column)) for column in range(left, right + 1)])
    copies = [[etree.fromstring(etree.tostring(item)) if item is not None else None for item in row] for row in kept]
    for index, row in enumerate(range(top, bottom + 1)):
        for offset, column in enumerate(range(left, right + 1)):
            source = copies[index][offset] if index < len(copies) else None
            sheet.put((row, column), "")
            if source is None:
                continue
            target = sheet.cells[row, column]
            for name in ("s", "t"):
                target.attrib.pop(name, None)
                if source.get(name) is not None:
                    target.set(name, source.get(name))
            target.extend(list(source))
    return sheet.save(), bottom - top + 1 - len(kept)


def split_text(data: bytes, number: int, chosen: str, mark: str) -> bytes:
    """The text of one column, divided into the columns to its right. Filled cells there are never overwritten."""
    sheet = Sheet(data, number)
    top, left, bottom, right = area(chosen)
    bottom = min(bottom, sheet.used()[0])
    if left != right or bottom < top or mark not in DELIMITERS:
        raise ValueError
    split = {}
    for row in range(top, bottom + 1):
        pieces = [part.strip() for part in sheet.value((row, left)).split(mark)]
        if mark == " ":
            pieces = [part for part in pieces if part] or [""]
        split[row] = pieces[:20]
    widest = max(map(len, split.values()))
    if widest < 2 or sheet.has_formula((top, left, bottom, left)) or any(
            sheet.value((row, column)) for row in split for column in range(left + 1, left + widest)):
        raise ValueError("no room")
    for row, pieces in split.items():
        for offset, piece in enumerate(pieces):
            sheet.put((row, left + offset), piece)
    return sheet.save()


def hide_rows(data: bytes, number: int, chosen: str, wanted: str) -> bytes:
    """Shows only the rows that meet every condition: "B greater 5" on each line. No condition shows all rows again."""
    sheet = Sheet(data, number)
    conditions = []
    for line in filter(None, wanted.split("\n")):
        column, test, value = (*line.split("\t"), "", "")[:3]
        if not re.fullmatch("[A-Z]{1,2}", column) or test not in TESTS or not value.strip() or len(value) > 60:
            raise ValueError
        conditions.append((place(column + "1")[1], test, value.strip()))
    if len(conditions) > 4:
        raise ValueError
    if not conditions:
        for row in sheet.root.iter(_N + "row"):
            row.set("hidden", "false")
        sheet.drop("autoFilter")
        _filter_name(sheet, None)
        return sheet.save()
    top, left, bottom, right = box = sheet.limit(chosen)
    if any(not left <= column <= right for column, _, _ in conditions):
        raise ValueError
    for number_ in range(top + 1, bottom + 1):
        passed = all(_meets(sheet, (number_, column), test, value) for column, test, value in conditions)
        sheet.row(number_).set("hidden", "false" if passed else "true")
    sheet.drop("autoFilter")
    outer = etree.Element(_N + "autoFilter", ref=named(box))
    signs = {"equal": "equal", "not": "notEqual", "greater": "greaterThan", "less": "lessThan"}
    for column in sorted({column for column, _, _ in conditions}):
        inner = etree.SubElement(etree.SubElement(outer, _N + "filterColumn", colId=str(column - left)),
                                 _N + "customFilters", attrib={"and": "1"})
        for _, test, value in [item for item in conditions if item[0] == column][:2]:
            shown = {"contains": f"*{value}*", "begins": f"{value}*"}.get(test, value)
            etree.SubElement(inner, _N + "customFilter", operator=signs.get(test, "equal"), val=shown)
    sheet.add(outer)
    _filter_name(sheet, box)
    return sheet.save()


def _filter_name(sheet: Sheet, box: tuple[int, int, int, int] | None) -> None:
    """The workbook also keeps the filtered area under a hidden name; an old one would bring the old area back."""
    book = tree(sheet.parts["xl/workbook.xml"])
    for item in list(book.iter(_N + "definedName")):
        if item.get("name") == "_xlnm._FilterDatabase" and item.get("localSheetId") == str(sheet.number):
            holder = item.getparent()
            holder.remove(item)
            if not len(holder):
                holder.getparent().remove(holder)
    sheet.parts["xl/workbook.xml"] = text_of(book)


def _meets(sheet: Sheet, at: Cell, test: str, wanted: str) -> bool:
    text, number = sheet.value(at).casefold(), sheet.number_at(at)
    if test in ("greater", "less"):
        if number is None or not re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,10})?", wanted):
            return False
        return number > float(wanted) if test == "greater" else number < float(wanted)
    wanted = wanted.casefold()
    if test == "contains":
        return wanted in text
    if test == "begins":
        return text.startswith(wanted)
    same = text == wanted or (number is not None and _same(number, wanted))
    return same if test == "equal" else not same


def _same(number: float, wanted: str) -> bool:
    try:
        return number == float(wanted)
    except ValueError:
        return False


# ---- Filling a column from one example -------------------------------------------------------------------------------

_CASES: tuple[Callable[[str], str], ...] = (str, str.lower, str.upper, str.title)
Piece = tuple[Any, ...]


def _pieces(row: list[str]) -> list[tuple[Piece, str]]:
    found: list[tuple[Piece, str]] = []
    for column, text in enumerate(row):
        words = re.findall(r"[\w\u0900-\u097f]+", text)
        options: list[tuple[Piece, str]] = [((column, "all", 0), text.strip())]
        for index, word in enumerate(words):
            options += [((column, "word", index), word), ((column, "word", index - len(words)), word),
                        ((column, "letter", index), word[:1]), ((column, "letter", index - len(words)), word[:1])]
        for piece, value in options:
            found += [((*piece, case), change(value)) for case, change in enumerate(_CASES) if value]
    return found


def _apply(plan: list[Piece | str], row: list[str]) -> str:
    out = ""
    for step in plan:
        if isinstance(step, str):
            out += step
            continue
        column, kind, index, case = step
        text = row[column].strip()
        if kind != "all":
            words = re.findall(r"[\w\u0900-\u097f]+", text)
            if not -len(words) <= index < len(words):
                return ""
            text = words[index] if kind == "word" else words[index][:1]
        out += _CASES[case](text)
    return out


def _plan(rows: list[list[str]], wanted: list[str]) -> list[Piece | str]:
    """The simplest way to build the first example from its row that also gives the other examples."""
    goal, options = wanted[0], _pieces(rows[0])
    states: dict[int, list[tuple[int, list[Piece | str]]]] = {0: [(0, [])]}
    for position in range(len(goal)):
        for cost, plan in sorted(states.get(position, []), key=lambda item: item[0])[:40]:
            for piece, value in options:
                if goal.startswith(value, position):
                    price = cost + 2 + piece[3] * (piece[3] > 0) + (piece[1] == "letter") * 2 + (piece[2] < 0)
                    states.setdefault(position + len(value), []).append((price, [*plan, piece]))
            # Letters that come from no cell cost more, so that real matches win.
            letter = goal[position]
            states.setdefault(position + 1, []).append(
                (cost + (6 if letter.isalnum() else 1), [*plan[:-1], plan[-1] + letter]
                 if plan and isinstance(plan[-1], str) else [*plan, letter]))
    for _, plan in sorted(states.get(len(goal), []), key=lambda item: item[0])[:200]:
        if any(not isinstance(step, str) for step in plan) and all(
                _apply(plan, row) == text for row, text in zip(rows, wanted, strict=True)):
            return plan
    raise ValueError("no pattern")


def fill_like(data: bytes, number: int, chosen: str) -> tuple[bytes, int]:
    """Continues the examples typed at the top of a column, using the filled columns to its left."""
    sheet = Sheet(data, number)
    column = area(chosen)[1]
    if column < 2:
        raise ValueError
    last = max((row for row, other in sheet.cells if other == column - 1 and sheet.value((row, other))), default=0)
    first = min((row for row, other in sheet.cells if other == column and sheet.value((row, other))), default=0)
    if not first or last <= first or last - first > 5000:
        raise ValueError
    left = column - 1
    while left > 1 and sheet.value((first, left - 1)):
        left -= 1
    rows = {row: [sheet.value((row, other)) for other in range(left, column)] for row in range(first, last + 1)}
    given = [row for row in rows if sheet.value((row, column))]
    if first == 1 and len(given) > 1 and last > 2:
        # A title above the examples follows no pattern; without it the examples may.
        try:
            plan = _plan([rows[row] for row in given], [sheet.value((row, column)) for row in given])
        except ValueError:
            given = given[1:]
            plan = _plan([rows[row] for row in given], [sheet.value((row, column)) for row in given])
    else:
        plan = _plan([rows[row] for row in given], [sheet.value((row, column)) for row in given])
    filled = 0
    for row in range(given[0], last + 1):
        text = "" if sheet.value((row, column)) else _apply(plan, rows[row])
        if text:
            sheet.put((row, column), text)
            filled += 1
    return sheet.save(), filled


# ---- Pivot tables ----------------------------------------------------------------------------------------------------


def relate(parts: dict[str, bytes], owner: str, kind: str, target: str) -> str:
    """A new relationship of `owner`; returns its id."""
    folder, _, name = owner.rpartition("/")
    path = f"{folder}/_rels/{name}.rels"
    space = "http://schemas.openxmlformats.org/package/2006/relationships"
    root = tree(parts[path]) if path in parts else etree.Element(f"{{{space}}}Relationships", nsmap={None: space})
    used = {item.get("Id") for item in root}
    key = next(f"rId{number}" for number in range(1, 5000) if f"rId{number}" not in used)
    etree.SubElement(root, f"{{{space}}}Relationship", Id=key, Type=kind if "://" in kind else f"{R}/{kind}", Target=target)
    parts[path] = text_of(root)
    return key


def declare(parts: dict[str, bytes], name: str, content: str) -> None:
    root = tree(parts["[Content_Types].xml"])
    space = etree.QName(root).namespace
    etree.SubElement(root, f"{{{space}}}Override", PartName="/" + name, ContentType=content)
    parts["[Content_Types].xml"] = text_of(root)


def declare_extension(parts: dict[str, bytes], extension: str, content: str) -> None:
    root = tree(parts["[Content_Types].xml"])
    space = etree.QName(root).namespace
    if not any(item.get("Extension") == extension for item in root):
        root.insert(0, etree.Element(f"{{{space}}}Default", Extension=extension, ContentType=content))
    parts["[Content_Types].xml"] = text_of(root)


def free_number(parts: dict[str, bytes], pattern: str) -> int:
    used = [int(match[1]) for name in parts if (match := re.fullmatch(pattern, name))]
    return max(used, default=0) + 1


def headings(data: bytes, number: int, chosen: str) -> list[str]:
    sheet = Sheet(data, number)
    top, left, _, right = sheet.limit(chosen)
    return [sheet.value((top, column)) or f"Column {letters(column)}" for column in range(left, right + 1)][:26]


def pivot(data: bytes, number: int, chosen: str, across: list[int], total: int) -> bytes:
    """A summary to the right of the data: rows by one column, optionally columns by another, and one total."""
    sheet = Sheet(data, number)
    top, left, bottom, right = box = sheet.limit(chosen)
    width = right - left + 1
    by_row, by_column, amount = across
    if (not 2 <= width <= 26 or not 0 <= total < len(TOTALS) or not 0 <= by_row < width or not -1 <= by_column < width
            or not 0 <= amount < width or len({by_row, by_column, amount}) < 3):
        raise ValueError
    names = [sheet.value((top, left + offset)).strip() for offset in range(width)]
    if not all(names) or len({name.casefold() for name in names}) != width:
        raise ValueError("headings")

    def element(name: str, /, **values: str) -> etree._Element:
        return etree.Element(_N + name, nsmap={None: M, "r": R}, **values)

    cache = element("pivotCacheDefinition", refreshOnLoad="1", recordCount="0")
    title = _sheet_title(sheet)
    etree.SubElement(etree.SubElement(cache, _N + "cacheSource", type="worksheet"), _N + "worksheetSource",
                     ref=named(box), sheet=title)
    fields = etree.SubElement(cache, _N + "cacheFields", count=str(width))
    counts = {}
    for offset, name in enumerate(names):
        items = etree.SubElement(etree.SubElement(fields, _N + "cacheField", name=name, numFmtId="0"), _N + "sharedItems")
        if offset not in (by_row, by_column):
            continue
        values = [(sheet.number_at((row, left + offset)), sheet.value((row, left + offset)))
                  for row in range(top + 1, bottom + 1)]
        unique = sorted(set(values), key=lambda item: (item[0] is None, item[0] or 0, item[1]))
        if len(unique) > 200:
            raise ValueError("too many groups")
        for figure, text in unique:
            if figure is not None:
                etree.SubElement(items, _N + "n", v=text)
            elif text:
                etree.SubElement(items, _N + "s", v=text)
            else:
                etree.SubElement(items, _N + "m")
        counts[offset] = len(unique)
        items.set("count", str(len(unique)))
    start = right + 2
    key = free_number(sheet.parts, r"xl/pivotTables/pivotTable(\d+)\.xml")
    if key > 1:
        start = sheet.used()[1] + 2
    end = named((top, start, top + 2 + counts[by_row], start + (counts.get(by_column, 0) or 0) + 1))
    book = tree(sheet.parts["xl/workbook.xml"])
    caches = book.find(_N + "pivotCaches")
    if caches is None:
        caches = etree.SubElement(book, _N + "pivotCaches")
    number_ = str(max((int(item.get("cacheId")) for item in caches), default=0) + 1)
    table = element("pivotTableDefinition", name=f"Summary{key}", cacheId=number_, dataCaption="Values")
    etree.SubElement(table, _N + "location", ref=end, firstHeaderRow="1", firstDataRow="2", firstDataCol="1")
    outer = etree.SubElement(table, _N + "pivotFields", count=str(width))
    for offset in range(width):
        if offset in counts:
            axis = "axisRow" if offset == by_row else "axisCol"
            items = etree.SubElement(etree.SubElement(outer, _N + "pivotField", axis=axis, showAll="0"), _N + "items",
                                     count=str(counts[offset] + 1))
            for index in range(counts[offset]):
                etree.SubElement(items, _N + "item", x=str(index))
            etree.SubElement(items, _N + "item", t="default")
        else:
            etree.SubElement(outer, _N + "pivotField", showAll="0", **({"dataField": "1"} if offset == amount else {}))
    etree.SubElement(etree.SubElement(table, _N + "rowFields", count="1"), _N + "field", x=str(by_row))
    if by_column >= 0:
        etree.SubElement(etree.SubElement(table, _N + "colFields", count="1"), _N + "field", x=str(by_column))
    how = TOTALS[total]
    label = f"{how.capitalize()} of {names[amount]}"
    etree.SubElement(etree.SubElement(table, _N + "dataFields", count="1"), _N + "dataField", name=label,
                     fld=str(amount), baseField="0", baseItem="0", **({"subtotal": how} if how != "sum" else {}))
    where = f"xl/pivotCache/pivotCacheDefinition{free_number(sheet.parts, r'xl/pivotCache/pivotCacheDefinition(.+)[.]xml')}.xml"
    path = f"xl/pivotTables/pivotTable{key}.xml"
    parts = sheet.parts
    parts[where], parts[path] = text_of(cache), text_of(table)
    short = where.removeprefix("xl/")
    relate(parts, path, "pivotCacheDefinition", "../" + short)
    relate(parts, sheet.path, "pivotTable", f"../pivotTables/pivotTable{key}.xml")
    link = relate(parts, "xl/workbook.xml", "pivotCacheDefinition", short)
    etree.SubElement(caches, _N + "pivotCache", cacheId=number_).set(f"{{{R}}}id", link)
    parts["xl/workbook.xml"] = text_of(book)
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    declare(parts, where, kind + "pivotCacheDefinition+xml")
    declare(parts, path, kind + "pivotTable+xml")
    return sheet.save()


def _sheet_title(sheet: Sheet) -> str:
    book = tree(sheet.parts["xl/workbook.xml"])
    return str([item.get("name") for item in book.iter(_N + "sheet")][sheet.number])


def range_names(data: bytes) -> list[str]:
    book = tree(unpack(data)["xl/workbook.xml"])
    return [str(item.get("name")) for item in book.iter(_N + "definedName")
            if not str(item.get("name")).startswith("_")][:200]
