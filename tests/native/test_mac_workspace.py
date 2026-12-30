"""Synthetic macOS office round trips and compatibility with previous local drafts."""

import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from docx import Document
from pypdf import PdfReader

from engine import mac_documents as office
from engine.mac_bundle import bundle_paths


class DraftTests(unittest.TestCase):
    def test_bounded_drafts(self):
        for kind, text, page in [("other", "test", 0), ("sheets", "x\t" * 26, 0),
                                 ("slides", "first", 1), ("slides", "x\f" * 30, 0), ("writer", "x" * 50001, 0)]:
            with self.assertRaises(ValueError):
                office.validate(kind, text, page, "plain")

    def test_literal_cells(self):
        self.assertNotIn("table:formula", office._sheet("=1+1\n=SUM(A1:A2)\n=SUM(B1:B2)"))
        self.assertIn("table:formula", office._sheet("1\n2\n=SUM(A1:A2)"))

    def test_previous_recovery_format(self):
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        import django

        django.setup()
        from engine.mac_workspace import recovery

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = recovery(root, "checkpoint", "", "slides", "First\fNext", 1, "plain")["document"]
            path = root / "draft-recovery" / (key + ".draft")
            self.assertEqual(path.read_bytes(), b"\x02\x01First\fNext")
            self.assertEqual(recovery(root, "restore", key, "writer", "", 0, "plain")["page"], 1)
            with self.assertRaises(ValueError):
                recovery(root, "remove", "../outside", "writer", "", 0, "plain")
            recovery(root, "remove", key, "writer", "", 0, "plain")
            self.assertFalse(path.exists())

    @unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires paired Apple bundle")
    def test_engine_roundtrips(self):
        app = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True)
        paths = bundle_paths(app)
        with patch.object(office, "paths", return_value=paths):
            text = "Report\nहिन्दी परीक्षण"
            data, png = office.render("writer", text, style="heading")
            self.assertTrue(png.startswith("iVBOR"))
            doc = Document(io.BytesIO(data))
            self.assertEqual([p.text for p in doc.paragraphs], text.splitlines())
            self.assertEqual(doc.paragraphs[0].style.name, "Heading 1")
            data, _ = office.render("sheets", "10\n25\n7\n=SUM(A1:A3)")
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                sheet = archive.read("xl/worksheets/sheet1.xml")
                self.assertIn(b"SUM(A1:A3)", sheet)
                self.assertIn(b"<v>42</v>", sheet)
            data, _ = office.render(
                "sheets", "10\n20\n=AVERAGE(A1:A2)\n=COUNT(A1:A2)\n=COUNTA(A1:A2)\n=MIN(A1:A2)\n=MAX(A1:A2)"
            )
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                from xml.etree import ElementTree

                xml = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))  # noqa: S314 - synthetic
                ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                expected = {"A3": ("AVERAGE(A1:A2)", 15), "A4": ("COUNT(A1:A2)", 2),
                            "A5": ("COUNTA(A1:A2)", 2), "A6": ("MIN(A1:A2)", 10),
                            "A7": ("MAX(A1:A2)", 20)}
                for cell in xml.findall(".//s:c", ns):
                    address = cell.get("r")
                    if address in expected:
                        formula, value = expected.pop(address)
                        self.assertEqual(cell.findtext("s:f", namespaces=ns), formula)
                        self.assertEqual(float(cell.findtext("s:v", namespaces=ns)), value)
                self.assertFalse(expected)
            data, _ = office.render("slides", "First\fNext\nभारत", 1)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self.assertIn("भारत", archive.read("ppt/slides/slide2.xml").decode())
            data, _ = office.render("writer", "Report", pdf=True)
            self.assertIn("Report", PdfReader(io.BytesIO(data)).pages[0].extract_text())
