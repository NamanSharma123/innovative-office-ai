"""Pure regression checks for restricted, safe typed-draft aggregates."""

import unittest
from xml.etree import ElementTree

from engine import mac_documents as office


class MacSheetFormulaTests(unittest.TestCase):
    def test_only_approved_aggregates_become_odf_formulas(self):
        for name in ("SUM", "AVERAGE", "COUNT", "COUNTA", "MIN", "MAX"):
            with self.subTest(name=name):
                cell = office._cell(f"={name}(B1:B3)", "B", 4)
                self.assertIn(f'table:formula="of:={name}([.B1:.B3])"', cell)

    def test_cyclic_cross_column_and_external_content_remains_text(self):
        for value in (
            "=SUM(B1:B4)", "=SUM(A1:A3)", "=COUNT(B3:B1)", "=AVERAGE(B0:B2)",
            '=WEBSERVICE("https://example.invalid/")', "=SUM(B1:B3)+1", "=SUM(B1:B3)\n",
            "=SUM(B1:C3)", "=SUM(B1:B3;B2:B3)", "=HYPERLINK(B1)",
        ):
            with self.subTest(value=value):
                cell = office._cell(value, "B", 4)
                self.assertNotIn("table:formula", cell)
                self.assertIn('office:value-type="string"', cell)

    def test_generated_sheet_is_well_formed_and_retains_formula_kind(self):
        root = ElementTree.fromstring(  # noqa: S314 - generated synthetic XML, not input
            office._HEADER + "<office:spreadsheet>" + office._sheet(
                "10\n20\ntext\n=AVERAGE(A1:A3)\n=COUNT(A1:A4)"
            ) + "</office:spreadsheet></office:body></office:document-content>"
        )
        ns = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0"}
        formulas = [cell.get("{" + ns["table"] + "}formula")
                    for cell in root.findall(".//table:table-cell", ns)]
        self.assertEqual([value for value in formulas if value],
                         ["of:=AVERAGE([.A1:.A3])", "of:=COUNT([.A1:.A4])"])
