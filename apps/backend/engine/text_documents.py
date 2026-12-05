"""Recognised or typed text saved as TXT, DOCX or XLSX. No formulas, macros or links are ever written."""

import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

MAX_ROWS = 20_000
MAX_COLUMNS = 200
MAX_CELL = 32_000
# Characters that XML 1.0 cannot carry.
_ILLEGAL = re.compile("[^\t\n\r\x20-퟿-�\U00010000-\U0010ffff]")

_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
    'spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.'
    'spreadsheetml.worksheet+xml"/>'
    "</Types>"
)
_RELATION = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{kind}" '
    'Target="{target}"/></Relationships>'
)
_WORKBOOK = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<sheets><sheet name="Text" sheetId="1" r:id="rId1"/></sheets></workbook>'
)


def clean(text: str) -> str:
    return _ILLEGAL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def write_txt(text: str, target: Path) -> None:
    target.write_text(clean(text), encoding="utf-8-sig", newline="\r\n")


def write_docx(text: str, target: Path) -> None:
    """One paragraph for each line."""
    from docx import Document

    document = Document()
    for line in clean(text).split("\n"):
        document.add_paragraph(line)
    with target.open("wb") as handle:
        document.save(handle)


def _column(number: int) -> str:
    name = ""
    while number:
        number, rest = divmod(number - 1, 26)
        name = chr(65 + rest) + name
    return name


def write_xlsx(text: str, target: Path) -> None:
    """One row for each line, one cell for each tab-separated part. Every cell is stored as text, so a value that
    begins with '=' stays text and is never calculated."""
    rows = []
    for number, line in enumerate(clean(text).split("\n")[:MAX_ROWS], start=1):
        cells = "".join(
            f'<c r="{_column(column)}{number}" t="inlineStr"><is><t xml:space="preserve">'
            f"{escape(value[:MAX_CELL])}</t></is></c>"
            for column, value in enumerate(line.split("\t")[:MAX_COLUMNS], start=1)
            if value
        )
        rows.append(f'<row r="{number}">{cells}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows)}</sheetData></worksheet>"
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _TYPES)
        archive.writestr("_rels/.rels", _RELATION.format(kind="officeDocument", target="xl/workbook.xml"))
        archive.writestr("xl/workbook.xml", _WORKBOOK)
        relation = _RELATION.format(kind="worksheet", target="worksheets/sheet1.xml")
        archive.writestr("xl/_rels/workbook.xml.rels", relation)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)


WRITERS = {"txt": write_txt, "docx": write_docx, "xlsx": write_xlsx}
