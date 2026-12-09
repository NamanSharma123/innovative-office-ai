"""TEST-FORM-07..: the built formulas, calculated by the real LibreOffice, agree with the builder's own sample result.

The comma form is written into a workbook in Excel's own file grammar (which always uses commas and English names), so
this is how LibreOffice reads an Excel file. The semicolon form is set through LibreOffice's API grammar, which is
the same as the argument separator of settings with a decimal comma. **Excel itself is not available here: nothing in
this file shows how Excel calculates them (NOT RUN).** Skips are NOT RUN.
"""

# ruff: noqa: E501  (the XML parts of the workbook are written as single literal lines)
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from test_engine_real import ENGINE, fixture, new_workdir

from engine import formulas
from engine.formulas import Condition, Spec

pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: LibreOffice is not installed")

ROWS = [
    ("Paper", 1200, "Pending"), ("Ink", 800, "Paid"), ("Chairs", 5400, "Pending"), ("Tea", 300, "Paid"),
    ("Files", 1500, "Paid"),
]
SAMPLE = "\n".join(f"{a}\t{b}\t{c}" for a, b, c in ROWS)


def _spec(function: str, *conditions: Condition, separator: str = ",") -> Spec:
    return Spec(function, "B", 2, 6, conditions, separator)


SPECS = [
    _spec("sum"), _spec("average"), _spec("count"), _spec("counta"), _spec("min"), _spec("max"),
    _spec("sum", Condition("C", "=", "Pending")), _spec("average", Condition("C", "=", "Paid")),
    _spec("count", Condition("B", ">", "1000")), _spec("counta", Condition("C", "=", "Paid")),
    _spec("sum", Condition("C", "=", "Paid"), Condition("B", ">", "500")),
    _spec("average", Condition("C", "=", "Paid"), Condition("B", ">=", "800")),
    _spec("count", Condition("C", "=", "Paid"), Condition("B", "<", "1000")),
    _spec("min", Condition("C", "=", "Pending")), _spec("max", Condition("C", "<>", "Pending")),
    _spec("share", Condition("C", "=", "Pending")),
    _spec("share", Condition("C", "=", "Paid"), Condition("B", ">", "500")),
]


def file_grammar(formula: str) -> str:
    """Excel files store the newer functions with a prefix (typed in the program, they have none)."""
    for name in ("MINIFS", "MAXIFS"):
        formula = formula.replace(name + "(", "_xlfn." + name + "(")
    return formula


def workbook(path: Path, specs: list[Spec]) -> list[str]:
    """A one-sheet workbook with the rows in A2:C6 and one formula per specification in column F."""
    data = {1: '<c r="A1" t="inlineStr"><is><t>Item</t></is></c>'}
    for number, (item, amount, status) in enumerate(ROWS, start=2):
        data[number] = (
            f'<c r="A{number}" t="inlineStr"><is><t>{item}</t></is></c><c r="B{number}"><v>{amount}</v></c>'
            f'<c r="C{number}" t="inlineStr"><is><t>{status}</t></is></c>'
        )
    references = []
    for index, spec in enumerate(specs):
        number = index + 1
        references.append(f"F{number}")
        formula = escape(file_grammar(formulas.build(spec).removeprefix("=")))
        data[number] = data.get(number, "") + f'<c r="F{number}"><f>{formula}</f></c>'
    cells = [f'<row r="{number}">{data[number]}</row>' for number in sorted(data)]
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(cells)}</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        package.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        package.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            '<sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        package.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        package.writestr("xl/worksheets/sheet1.xml", sheet)
    return references


def test_the_comma_form_is_calculated_by_libreoffice_to_the_builders_own_result(tmp_path: Path) -> None:
    """TEST-FORM-07: every function and condition form, 17 cases, read from an Excel-grammar workbook."""
    work = new_workdir(tmp_path)
    path = work / "formulas.xlsx"
    references = workbook(path, SPECS)
    found = fixture(work, "calc_formulas", (), path=str(path), cells=references)["workbook"]
    sample = formulas.parse_sample(SAMPLE)
    for spec, cell in zip(SPECS, found, strict=True):
        expected = formulas.evaluate(spec, sample)
        assert cell["error"] == 0, (formulas.build(spec), cell)
        assert expected is not None
        assert Decimal(str(cell["value"])).quantize(Decimal("0.000001")) == expected.quantize(Decimal("0.000001")), (
            formulas.build(spec), cell, expected,
        )


def test_the_semicolon_form_is_calculated_to_the_same_values(tmp_path: Path) -> None:
    """TEST-FORM-08: for settings with a decimal comma. LibreOffice's API reads the semicolon form."""
    work = new_workdir(tmp_path)
    path = work / "formulas.xlsx"
    workbook(path, SPECS[:1])
    semicolon = [(f"H{index + 1}", formulas.build(Spec(**{**spec.__dict__, "separator": ";"}))) for index, spec in enumerate(SPECS)]
    found = fixture(work, "calc_formulas", (), path=str(path), cells=[], api=semicolon)["api"]
    sample = formulas.parse_sample(SAMPLE)
    for spec, cell in zip(SPECS, found, strict=True):
        expected = formulas.evaluate(spec, sample)
        assert cell["error"] == 0 and expected is not None, (cell, spec)
        assert Decimal(str(cell["value"])).quantize(Decimal("0.000001")) == expected.quantize(Decimal("0.000001")), (
            cell, expected,
        )
    assert ";" in semicolon[6][1] and "," not in semicolon[6][1].replace('"', "")


def test_a_hostile_text_value_is_only_text_in_libreoffice_too(tmp_path: Path) -> None:
    """TEST-FORM-09: the quote-doubling rule holds in the real engine: the value is compared as text, nothing runs."""
    work = new_workdir(tmp_path)
    path = work / "formulas.xlsx"
    spec = _spec("count", Condition("C", "=", 'x"),0)+SUM(A1:A9)+IF(1,"'))
    references = workbook(path, [spec])
    cell = fixture(work, "calc_formulas", (), path=str(path), cells=references)["workbook"][0]
    assert cell["error"] == 0 and cell["value"] == 0, cell
