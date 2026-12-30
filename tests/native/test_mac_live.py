"""Synthetic Apple Silicon interactive sessions. Use IOAI_TEST_BUNDLE pointing to a self-contained app."""
import io
import os
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires local Apple bundle")
class LiveTests(unittest.TestCase):
    def setUp(self):
        import django

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        django.setup()
        from engine import mac_live
        from engine.mac_bundle import bundle_paths

        self.api = mac_live
        helper, engine = bundle_paths(Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True))
        if os.getenv("IOAI_TEST_HELPER"):
            helper = Path(os.environ["IOAI_TEST_HELPER"]).resolve(strict=True)
        self.enterContext(patch.object(mac_live.office, "paths", return_value=(helper, engine)))

    def test_rejected(self):
        for op, text, x in [("script", "", 0), ("font", "unknown", 0), ("key", "Macro", 0), ("size", "", 999)]:
            with self.assertRaises(ValueError):
                self.api.encode("writer", op, text, [x, 0, 0, 0])
        with self.assertRaises(ValueError):
            self.api.encode("sheets", "text", "=1+1", [0]*4)

    def exercise(self, kind, text, edit):
        session = self.api.Session(kind, text, 0, "plain")
        try:
            self.assertEqual(session.send("view")["result"], "ok")
            edit(session.send)
            self.assertEqual(session.send("save")["result"], "ok")
            data = session.output("save").read_bytes()
            self.assertEqual(session.send("pdf")["result"], "ok")
            self.assertTrue(session.output("pdf").read_bytes().startswith(b"%PDF"))
        finally:
            session.close()
        reopened = self.api.Session(kind, "", 0, "plain", data)
        try:
            self.assertTrue(reopened.send("view")["png"].startswith("iVBOR"))
        finally:
            reopened.close()
        return zipfile.ZipFile(io.BytesIO(data))

    def test_writer(self):
        def edit(send):
            send("text", "Report भारत")
            for op in ("all", "bold", "italic", "underline"):
                send(op)
            send("size", box=[22, 0, 0, 0])
            send("font", "Arial")
            send("key", "ArrowRight")
            send("key", "Enter")
            send("table", box=[3, 3, 0, 0])
            image = io.BytesIO()
            Image.new("RGB", (110, 62), "orange").save(image, "PNG")
            send("image", image=image.getvalue())

        with self.exercise("writer", "", edit) as archive:
            xml = archive.read("word/document.xml").decode()
            for tag in ("Report", "भारत", "Arial", 'w:sz w:val="44"', "<w:b/>", "<w:i/>", "<w:u ", "<w:tbl>"):
                self.assertIn(tag, xml)
            self.assertTrue(any(name.startswith("word/media/") for name in archive.namelist()))

    def test_safe_aggregate(self):
        for invalid in ("=SUM(Z1:A5)", "=SUM(A2:A1)", "=SUM(XFE1:XFE3)", "=SUM(A1:A2)+1", "=NOW()"):
            with self.assertRaises(ValueError):
                self.api.encode("sheets", "aggregate", invalid, [0]*4)

        from openpyxl import load_workbook

        expected = {"SUM": 30, "AVERAGE": 15, "MIN": 10, "MAX": 20, "COUNT": 2, "COUNTA": 2}

        def edit(send):
            send("click", box=[500, 100, 1, 0])
            for function in expected:
                self.assertEqual(send("aggregate", f"={function}(B2:B3)")["result"], "ok")
                send("key", "ArrowDown")

        with self.exercise("sheets", "Total\tQty\nPen\t20\nInk\t10", edit) as archive:
            # Compare the exact saved formula and its engine-computed cached value at the same address.
            archive.fp.seek(0)
            data = archive.fp.read()
        formulas = load_workbook(io.BytesIO(data))
        values = load_workbook(io.BytesIO(data), data_only=True)
        try:
            for row, (function, value) in enumerate(expected.items(), start=1):
                with self.subTest(function=function):
                    self.assertEqual(formulas.active[f"A{row}"].value, f"={function}(B2:B3)")
                    self.assertEqual(values.active[f"A{row}"].value, value)
        finally:
            formulas.close()
            values.close()

    def test_sheets(self):
        def edit(send):
            send("click", box=[3000, 330, 1, 0])
            send("text", "123")
            send("filter")
            send("drag", box=[500, 100, 3100, 640])
            send("chart")

        with self.exercise("sheets", "Item\tQty\nPen\t20\nInk\t10", edit) as archive:
            self.assertIn(b"Sheet1!$B$2:$B$3", archive.read("xl/charts/chart1.xml"))
            sheet = archive.read("xl/worksheets/sheet1.xml")
            self.assertIn(b'autoFilter ref="A1:B3"', sheet)
            self.assertIn(b"<v>123</v>", sheet)

    def test_slides(self):
        def edit(send):
            send("click", box=[4000, 1500, 2, 0])
            send("text", " Hello भारत")
            self.assertEqual(send("duplicate")["geometry"][3], 2)
            send("layout", box=[3, 0, 0, 0])

        with self.exercise("slides", "Title\nBody", edit) as archive:
            for slide in (1, 2):
                self.assertIn("भारत", archive.read(f"ppt/slides/slide{slide}.xml").decode())

    def test_writer_toolbar(self):
        def edit(send):
            send("style", "Heading 1")
            page = send("paper", box=[14800, 21000, 0, 0])
            self.assertAlmostEqual(page["geometry"][1], page["geometry"][5], delta=4)
            send("find", "Apple")
            send("replace", "Apple\nBerry")

        with self.exercise("writer", "Apple Apple", edit) as archive:
            xml = archive.read("word/document.xml").decode()
            self.assertIn('w:pStyle w:val="Heading1"', xml)
            self.assertIn('w:pgSz w:w="8391" w:h="11906"', xml)
            self.assertIn("Berry Berry", xml)

    def test_sheet_toolbar(self):
        def edit(send):
            send("replace", "Apple\nBerry")
            for op, x, y in (("center", 500, 100), ("left", 2600, 100), ("right", 500, 350)):
                send("click", box=[x, y, 1, 0])
                send(op)

        with self.exercise("sheets", "Apple\t1\nApple\t2", edit) as archive:
            self.assertIn(b"Berry", archive.read("xl/sharedStrings.xml"))
            styles = archive.read("xl/styles.xml").decode()
            for alignment in ("center", "left", "right"):
                self.assertIn(f'horizontal="{alignment}"', styles)

    def test_slide_order(self):
        def edit(send):
            send("part", box=[1, 0, 0, 0])
            self.assertEqual(send("up")["geometry"][4], 0)
            self.assertEqual(send("down")["geometry"][4], 1)
            send("up")

        with self.exercise("slides", "First\fSecond", edit) as archive:
            self.assertIn(b"Second", archive.read("ppt/slides/slide1.xml"))
            self.assertIn(b"First", archive.read("ppt/slides/slide2.xml"))

    def test_refuse_invalid_toolbar_arguments(self):
        for kind, op, text in (("writer", "style", "invalid"), ("writer", "paper", ""),
                               ("sheets", "replace", "item\n=12"), ("sheets", "replace", "x\na\nb")):
            with self.assertRaises(ValueError):
                self.api.encode(kind, op, text, [0]*4)

    def test_confirm_print(self):
        import AppKit
        from pypdf import PdfWriter

        from ioai_launcher.macos import _print_operation

        AppKit.NSApplication.sharedApplication()
        writer = PdfWriter()
        writer.add_blank_page(width=600, height=800)
        data = io.BytesIO()
        writer.write(data)
        operation = _print_operation(data.getvalue())
        self.assertIsNotNone(operation)
        self.assertTrue(operation.showsPrintPanel())

    def test_document_clipboard(self):
        def edit(send):
            send("all")
            send("copy")
            send("key", "ArrowRight")
            send("key", "Enter")
            send("paste")
            send("all")
            send("cut")
            send("paste")

        with self.exercise("writer", "RibbonCopy", edit) as archive:
            self.assertEqual(archive.read("word/document.xml").count(b"RibbonCopy"), 2)

    def test_sheet_input_limits(self):
        import json

        for name in ("", "  ", "Budget/Report", "Q"*32, "x\0y", "Q:1", "Budget\n"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.api.encode("sheets", "addsheet", name, [2, 0, 0, 0])
        for index in (0, 31):
            with self.assertRaises(ValueError):
                self.api.encode("sheets", "addsheet", "Budget", [index, 0, 0, 0])
        _, data = self.api.encode("sheets", "addsheet", "बजट 2", [2, 0, 0, 0])
        self.assertEqual(json.loads(data)["Name"]["value"], "बजट 2")
        with self.assertRaises(ValueError):
            self.api.encode("writer", "addsheet", "Budget", [2, 0, 0, 0])

    def test_selection_protocol(self):
        for payload in (b"cell", b"cell\0", b"cell\0x", b"x\0y\0"*65):
            with self.assertRaises(OSError):
                self.api._state(payload)
        self.assertEqual(self.api._state(b"cell\0\0bold\0false\0"), {"cell": "", "bold": "false"})

    def test_selection_feedback(self):
        import time

        def edit(send):
            send("all")
            send("font", "Arial")
            send("size", box=[22, 0, 0, 0])
            send("bold")
            for bold in ("true", "false"):
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    state = send("selection")["selection"]
                    if state.get("bold") == bold and state.get("size") == "22" and state.get("family") == "Arial":
                        break
                    time.sleep(.1)
                else:
                    self.fail("no formatting feedback")
                if bold == "true":
                    send("bold")

        self.exercise("writer", "Native text", edit).close()

    def test_multiple_sheets(self):
        def edit(send):
            self.assertEqual(send("selection")["selection"]["cell"], "Item")
            send("addrow")
            send("addcolumn")
            added = send("addsheet", "Budget")
            self.assertEqual(added["sheets"], ["Sheet1", "Budget"])
            self.assertEqual(added["geometry"][4], 1)
            send("text", "भारत")
            with self.assertRaises(ValueError):
                send("addsheet", "budget")
            self.assertEqual(send("sheet", box=[0, 0, 0, 0])["geometry"][4], 0)
            self.assertEqual(send("sheet", box=[1, 0, 0, 0])["selection"]["cell"], "भारत")

        with self.exercise("sheets", "Item\t10\nPen\t22", edit) as archive:
            self.assertIn(b'name="Budget"', archive.read("xl/workbook.xml"))
            self.assertIn(b'r="C3"', archive.read("xl/worksheets/sheet1.xml"))
            self.assertIn("भारत", archive.read("xl/sharedStrings.xml").decode())
            self.assertIn(b'r="A1"', archive.read("xl/worksheets/sheet2.xml"))
