"""The newer ribbon commands and the templates, run by the real macOS engine. Needs IOAI_TEST_BUNDLE."""

import dataclasses
import io
import os
import re
import secrets
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


class RibbonBase(unittest.TestCase):
    """An open live editor with the real engine, a private folder and made-up keys."""

    def setUp(self):
        import django

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        django.setup()
        from django.test import override_settings

        from core import document_views
        from core.private_dirs import ensure_private_directory
        from engine import mac_checkpoints, mac_live
        from engine.mac_bundle import bundle_paths
        from jobs.database import configure, open_database

        self.api = mac_live
        bundle = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True)
        helper, engine = bundle_paths(bundle)
        if os.getenv("IOAI_TEST_HELPER"):
            helper = Path(os.environ["IOAI_TEST_HELPER"]).resolve(strict=True)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        open_database(ensure_private_directory(self.folder / "db"))
        self.addCleanup(configure, None)
        self.addCleanup(mac_live.shutdown)
        self.enterContext(patch.object(mac_live.office, "paths", return_value=(helper, engine)))
        self.enterContext(override_settings(IOAI_DATA_DIR=str(self.folder)))
        self.enterContext(patch.object(mac_checkpoints, "key", return_value=secrets.token_bytes(32)))
        contents = bundle / "Contents"
        self.enterContext(patch.object(sys, "executable", str(contents / "MacOS/Innovative Office AI")))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(sys, "_MEIPASS", str(contents / "Frameworks"), create=True))
        self.pickers = document_views
        self.addCleanup(document_views.set_save_picker, None)
        self.addCleanup(document_views.set_signed_picker, None)

    def call(self, kind, operation, **more):
        form = self.api.LiveInput(data={"kind": kind, "operation": operation, **more})
        self.assertTrue(form.is_valid(), form.errors)
        return self.api.dispatch(form.validated_data)

    def begin(self, kind, **more):
        reply = self.call(kind, "start", **more)
        self.assertEqual(reply["result"], "ok")
        key = reply["document"]
        return key, lambda operation, **rest: self.call(kind, operation, document=key, **rest)

    def exported(self, key):
        return zipfile.ZipFile(io.BytesIO(self.api._export(self.api._sessions[key])))

    def state(self, key):
        time.sleep(0.4)
        return self.api._sessions[key].send("selection")["selection"]


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires local Apple bundle")
class RibbonTests(RibbonBase):
    # ---- Writer ----

    def test_writer_margins_are_written_and_kept(self):
        key, send = self.begin("writer")
        send("text", text="Margins")
        self.assertTrue(send("margins", x=1)["rebuilt"])
        self.assertEqual(self.api.unsaved(), 1)
        send("text", text="More ")  # the document is still editable under the same identifier
        with self.exported(key) as file:
            xml = file.read("word/document.xml").decode()
        self.assertRegex(xml, r'<w:pgMar [^>]*w:left="720"')
        self.assertIn("Margins", xml)
        self.assertIn("More", xml)
        for wrong in ({"x": 9}, {"x": -1}):
            with self.assertRaises(ValueError):
                send("margins", **wrong)

    def test_writer_shapes_and_ink_stay_on_the_page_and_the_context_is_reported(self):
        key, send = self.begin("writer")
        send("text", text="Drawing")
        self.assertNotIn(self.state(key).get("context"), ("Draw", "Table"))
        send("rectangle")
        self.assertEqual(self.state(key)["context"], "Draw")
        box = self.api._sessions[key].send("view")["geometry"][11:15]
        self.assertGreater(min(box[:3]), 0, "the shape must not hang over the edge of the page")
        send("key", text="Escape")
        send("table", x=2, y=2)  # at once: the engine must have left the shape
        with self.exported(key) as file:
            self.assertEqual(file.read("word/document.xml").decode().count("<w:tbl>"), 1)
        send("undo")
        send("ink", text="3000 6000 3300 6600 3600 6000;4000 6000 4400 6500", x=2, y=1)
        send("table", x=2, y=2)
        # The engine reports it a moment after the command, and the editor asks again after each command too.
        for _ in range(20):
            if self.state(key)["context"] == "Table":
                break
            time.sleep(0.1)
        self.assertEqual(self.state(key)["context"], "Table")
        with self.exported(key) as file:
            xml = file.read("word/document.xml").decode()
        # Word files hold a freehand line as a shape with a path and its own colour.
        self.assertEqual(len(re.findall(r'<v:shape [^>]*path="m[^>]*><v:stroke color="#ad2525"', xml)), 2)

    def test_letters_for_a_list_of_people(self):
        from pypdf import PdfReader

        target = self.folder / "letters.pdf"
        self.pickers.set_save_picker(lambda _suffix: str(target))
        key, send = self.begin("writer")
        send("text", text="Dear \u00abName\u00bb, your city is \u00abCity\u00bb. Regards to \u00abName\u00bb.")
        reply = send("merge", text="Name,City\nAsha,Pune\n\u0930\u0935\u093f,Delhi\nMeera")
        self.assertEqual((reply["result"], reply["letters"]), ("ok", 3))
        self.assertIsNotNone(reply["recent"])
        pages = [" ".join(page.extract_text().split()) for page in PdfReader(target).pages]
        self.assertEqual(len(pages), 3)
        self.assertIn("Dear Asha, your city is Pune. Regards to Asha.", pages[0])
        self.assertIn("Delhi", pages[1])
        self.assertNotIn("Asha", pages[1] + pages[2])
        self.assertIn("Dear Meera, your city is .", pages[2])
        with self.exported(key) as file:  # the open letter still has its fields
            self.assertIn("\u00abName\u00bb", file.read("word/document.xml").decode())
        self.assertEqual(send("merge", text="Phone\n1")["result"], "no_fields")

    # ---- Sheets ----

    def test_sheet_page_shapes_and_ink(self):
        key, send = self.begin("sheets", text="a\tb\n1\t2")
        send("rectangle")
        self.assertIn(self.state(key)["context"], ("Draw", "DrawLine"))
        self.assertGreaterEqual(min(self.api._sessions[key].send("view")["geometry"][11:13]), 0)
        send("key", text="Escape")
        send("ink", text="3000 5000 3500 5600 4000 5000", x=1, y=0)
        with self.exported(key) as file:
            drawing = file.read("xl/drawings/drawing1.xml").decode()
        self.assertIn("custGeom", drawing)
        send("sheetpage", x=1, y=1)
        with self.exported(key) as file:
            xml = file.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn('orientation="landscape"', xml)
        self.assertRegex(xml, r'<pageMargins left="0.25"')
        self.assertIn("xl/drawings/drawing1.xml", file.namelist())

    # ---- Slides ----

    def test_transitions_animations_and_ink_survive_the_engine(self):
        key, send = self.begin("slides", text="One\nfirst\fTwo\nsecond")
        send("transition", x=2, y=1)
        self.assertEqual([item["transition"] for item in send("effects")["effects"]], [2, 2])
        send("part", x=1)
        reply = send("transition", x=1, y=0)
        self.assertEqual(reply["geometry"][4], 1, "the same slide stays in view")
        send("animate", x=3)
        looks = lambda: [(item["transition"], item["animations"]) for item in send("effects")["effects"]]  # noqa: E731
        self.assertEqual(looks(), [(2, 0), (1, 2)])
        send("ink", text="3000 5000 3500 5600 4000 5000;5000 5000 5600 5200", x=3, y=2)
        with self.exported(key) as file:
            xml = file.read("ppt/slides/slide2.xml").decode()
        self.assertEqual(xml.count("<a:custGeom>"), 2)
        self.assertIn("187954", xml)
        self.assertIn("ppt_y", xml)
        self.assertEqual(looks()[1], (1, 2))
        send("animate", x=0)
        send("transition", x=0, y=1)
        self.assertEqual(looks(), [(0, 0)] * 2)
        from pptx import Presentation

        deck = Presentation(io.BytesIO(self.api._export(self.api._sessions[key])))
        self.assertEqual(len(deck.slides), 2)

    def test_slides_find_reports_what_is_missing(self):
        key, send = self.begin("slides", text="Budget\nfirst\fTwo\nsecond")
        send("find", text="zebra")
        self.assertEqual(self.state(key).get("search"), "none")
        send("find", text="second")
        self.assertNotEqual(self.state(key).get("search"), "none")
        self.assertEqual(self.api._sessions[key].send("view")["geometry"][4], 1)

    def test_a_sharp_picture_has_twice_the_pixels(self):
        import base64

        from PIL import Image

        key, send = self.begin("slides", text="Sharp")
        sizes = [Image.open(io.BytesIO(base64.b64decode(send(name)["png"]))).size for name in ("view", "sharp", "view")]
        self.assertEqual(sizes, [(960, 540), (1920, 1080), (960, 540)])

    # ---- templates ----

    def built_in(self, kind, part, half):
        from engine.office_templates import IDS

        names = IDS[kind][half::2]
        for name in names:
            with self.subTest(template=name):
                key, send = self.begin(kind, template=name)
                self.assertEqual(self.api.unsaved(), 0)
                with self.exported(key) as file:
                    text = re.sub("<[^>]+>", " ", file.read(part).decode())
                self.assertIn("[", text, "a place for the user to fill in")
                self.assertNotIn("Err:", text)
                send("text", text="x")
                self.assertEqual(self.api.unsaved(), 1)
                self.assertEqual(send("close")["result"], "closed")

    def test_writer_templates_a(self):
        self.built_in("writer", "word/document.xml", 0)

    def test_writer_templates_b(self):
        self.built_in("writer", "word/document.xml", 1)

    def test_slides_templates_a(self):
        self.built_in("slides", "ppt/slides/slide1.xml", 0)

    def test_slides_templates_b(self):
        self.built_in("slides", "ppt/slides/slide1.xml", 1)

    def calculated(self, name, changes):
        """The values the engine calculates after these cells ("B4") of the template are filled in."""
        from openpyxl import load_workbook

        from engine import office_templates

        table = office_templates.SHEETS[name]
        rows = [[kind, list(cells)] for kind, cells in table.rows]
        for address, value in changes.items():
            rows[int(address[1:]) - 3][1][ord(address[0]) - 65] = value
        filled = dataclasses.replace(table, rows=tuple((kind, tuple(cells)) for kind, cells in rows))
        with patch.dict(office_templates.SHEETS, {name: filled}):
            key, send = self.begin("sheets", template=name)
        data = io.BytesIO(self.api._export(self.api._sessions[key]))
        send("close")
        book = load_workbook(data, data_only=True)
        for row in book.active.iter_rows():
            for cell in row:
                self.assertNotRegex(str(cell.value), r"^(#|Err:)", f"{name} {cell.coordinate}")
        formulas = load_workbook(data)
        self.assertTrue(any(str(cell.value).startswith("=") for row in formulas.active.iter_rows() for cell in row))
        return lambda address: book.active[address].value

    def test_sheet_templates_money(self):
        value = self.calculated("salary-sheet", {"B4": 20000, "C4": 8000, "D4": 1000, "E4": 1800, "F4": 200})
        self.assertEqual((value("G4"), value("G14")), (27000, 27000))
        value = self.calculated("expense-tracker", {"D4": 100, "D5": 40, "C9": "Travel", "D9": 25})
        self.assertEqual((value("G4"), value("D21"), value("G21")), (125, 165, 165))
        value = self.calculated("monthly-budget", {"B4": 500, "C4": 450, "B8": 200, "C8": 210})
        self.assertEqual((value("D8"), value("B16"), value("C16"), value("D16")), (-10, 300, 240, 60))
        value = self.calculated("profit-and-loss", {"B4": 1000, "B8": 400, "B9": 100, "B16": 50})
        self.assertEqual((value("B15"), value("B17")), (500, 450))

    def test_sheet_templates_registers(self):
        for name in ("sales-register", "purchase-register", "invoice-register"):
            value = self.calculated(name, {"D4": 1000, "D5": 99.99, "E5": 5})
            self.assertEqual((value("F4"), value("G4"), value("F5")), (180, 1180, 5))
            self.assertAlmostEqual(value("G16"), 1284.99)

    def test_sheet_templates_counts(self):
        value = self.calculated("attendance-register", {"B4": "P", "C4": "P", "D4": "A", "E4": "L"})
        self.assertEqual((value("I4"), value("J4"), value("K4"), value("I16")), (2, 1, 1, 2))
        value = self.calculated("stock-management", {"C4": 10, "D4": 5, "E4": 12, "G4": 3})
        self.assertEqual((value("F4"), value("H4"), value("F16")), (3, "Order now", 3))
        value = self.calculated("student-marksheet", {"B4": 40, "C4": 50, "D4": 60, "E4": 70, "F4": 80, "B5": 20})
        self.assertEqual((value("G4"), value("H4"), value("I4"), value("I5")), (300, 60, "Pass", "Fail"))
        self.assertFalse(value("I6"))

    def test_sheet_templates_tax_and_loan(self):
        value = self.calculated("emi-calculator", {})
        self.assertAlmostEqual(value("B8"), 8791.59, places=2)
        self.assertEqual(self.calculated("emi-calculator", {"B5": 0, "B4": 1200})("B8"), 100)
        value = self.calculated("gst-calculator", {"B4": 2, "C4": 100})
        self.assertEqual((value("E4"), value("F4"), value("G4"), value("H4"), value("H12")), (200, 18, 18, 236, 236))
        # 15,00,000 taxable: 20,000 + 40,000 + 45,000, and 4% cess. Up to 12,00,000 no tax is due.
        value = self.calculated("income-tax-calculator", {"B4": 1575000})
        self.assertEqual((value("B6"), value("B18"), value("B19")), (1500000, 105000, 109200))
        self.assertEqual(self.calculated("income-tax-calculator", {"B4": 1275000})("B19"), 0)

    def test_own_templates_from_save_to_import(self):
        from engine import mac_templates

        def ask(operation, **more):
            form = mac_templates.TemplateInput(data={"operation": operation, **more})
            self.assertTrue(form.is_valid(), form.errors)
            return mac_templates.dispatch(form.validated_data)

        key, send = self.begin("writer")
        send("text", text="Our own letter")
        uid = send("savetemplate", text="Office letter \u092a\u0924\u094d\u0930")["template"]
        send("close")
        listed, = ask("list")["templates"]
        self.assertEqual((listed["template"], listed["name"]), (uid, "Office letter \u092a\u0924\u094d\u0930"))
        self.assertTrue(listed["png"].startswith("iVBOR"))
        stored, = (self.folder / "templates").iterdir()
        self.assertNotIn(b"Office letter", stored.read_bytes())

        key, send = self.begin("writer", template=uid)
        with self.exported(key) as file:
            self.assertIn("Our own letter", file.read("word/document.xml").decode())
        send("close")

        target = self.folder / "out.docx"
        asked = []
        self.pickers.set_save_picker(lambda _suffix, name="": asked.append(name) or str(target))
        self.assertEqual(ask("export", kind="writer", template=uid), {"result": "ok", "name": "out.docx"})
        self.assertEqual(asked, ["Office letter \u092a\u0924\u094d\u0930"])
        ask("rename", kind="writer", template=uid, name="Renamed")
        ask("remove", kind="writer", template=uid)
        self.assertEqual(ask("list")["templates"], [])

        self.pickers.set_signed_picker(lambda _suffix: str(target))
        self.assertEqual(ask("import", kind="writer"), {"result": "ok"})
        self.assertEqual([item["name"] for item in ask("list")["templates"]], ["out"])
        stranger = self.folder / "stranger.docx"
        stranger.write_bytes(target.read_bytes() + b" ")
        self.pickers.set_signed_picker(lambda _suffix: str(stranger))
        self.assertEqual(ask("import", kind="writer"), {"result": "unknown"})
        self.assertEqual(len(ask("list")["templates"]), 1)
        with self.assertRaises((OSError, ValueError)):
            ask("remove", kind="sheets", template=uid)
        damaged, = (self.folder / "templates").iterdir()
        damaged.write_bytes(damaged.read_bytes()[:-1] + b"?")
        self.assertEqual((ask("list")["templates"], ask("list")["blocked"]), ([], 1))
