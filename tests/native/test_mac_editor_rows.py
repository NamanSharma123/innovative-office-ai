"""The everyday commands of Writer, Sheets and Slides against the real engine. Needs IOAI_TEST_BUNDLE."""

import base64
import io
import os
import re
import sys
import unittest

from tests.native.test_mac_tools import ToolTests


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires local Apple bundle")
class EditorRowTests(ToolTests):
    def runs(self, xml):
        return re.sub("<[^>]+>", "", xml)

    def test_rows_writer_text(self):
        """Languages mixed in one paragraph, symbols, and text from an input method arrive unchanged."""
        key, send = self.begin("writer")
        for part in (
            "Total \u20b9500 \u2248 ",
            "\u0915\u094d\u0937\u0924\u094d\u0930\u093f\u092f \u0936\u094d\u0930\u0940 ",
            "\u0ba4\u0bae\u0bbf\u0bb4\u0bcd ",
            "\u65e5\u672c ",
            "\u0627\u0644\u0639 ",
            "\U0001f600",
        ):
            send("text", text=part)
        text = self.runs(self.words(key))
        self.assertIn(
            "Total \u20b9500 \u2248 \u0915\u094d\u0937\u0924\u094d\u0930\u093f\u092f \u0936\u094d\u0930\u0940 "
            "\u0ba4\u0bae\u0bbf\u0bb4\u0bcd \u65e5\u672c \u0627\u0644\u0639 \U0001f600",
            text,
        )
        self.assertRegex(next((found for _ in range(12) if (found := self.state(key).get("words"))), ""), r"\d+ words?")

    def test_rows_sheet_scrolls_between_whole_screens(self):
        """The view starts at any row and column, and a click there still finds the right cell."""
        key, send = self.begin("sheets")
        session = self.api._sessions[key]
        first = send("part", x=1, y=0, width=0, height=0)["geometry"]
        self.assertEqual(first[2], 9690)
        moved = send("part", x=1, y=0, width=510, height=1290)["geometry"]
        self.assertEqual((moved[2], moved[14]), (9690 + 510, 1290))
        send("click", x=700, y=700, width=1)
        clicked = session.geometry
        self.assertGreaterEqual(clicked[7], 10200)
        self.assertLess(clicked[7], 10200 + 700)
        self.assertLessEqual(clicked[6], 1290 + 700)
        before = session.geometry[2]
        for wrong in ({"width": 9690}, {"height": 13590}, {"x": 400}, {"y": 60}):
            self.assertNotEqual(send("part", **wrong)["result"], "ok")
        self.assertEqual(session.geometry[2], before)

    def test_rows_view_follows_the_caret(self):
        """What is typed is always in view: after a long text, after looking elsewhere, and past the edge of a sheet."""
        key, send = self.begin("writer")
        shown = send("text", text="A line of text.\n" * 200)["geometry"]
        self.assertGreater(shown[2], 0)
        self.assertEqual(send("part")["geometry"][2], 0)  # looking at the first page moves nothing
        shown = send("text", text="x")["geometry"]
        self.assertTrue(shown[2] <= shown[7] < shown[2] + shown[1], shown)
        send("close")
        key, send = self.begin("sheets")
        for _ in range(45):
            shown = send("key", text="ArrowDown")["geometry"]
        self.assertGreater(shown[2], 0)
        self.assertTrue(shown[2] <= shown[7] and shown[7] + shown[9] <= shown[2] + 9690, shown)
        for _ in range(45):
            shown = send("key", text="ArrowUp")["geometry"]
        self.assertEqual(shown[2], 0)

    def test_rows_sheet_paste_of_several_rows(self):
        """A pasted table fills its cells, at the chosen place, and markup in it stays text."""
        key, send = self.begin("sheets")
        send("text", text="Name\tQty\tDay\n"
             "\u092d\u093e\u0930\u0924 & <b>x</b>\t007.5\t2026-01-15\n\tlast\t<img src=x>\n")
        many = "\n".join("\t".join(str(row * 7 + column) for column in range(8)) for row in range(1, 201))
        send("goto", text="C301")
        send("text", text=many)
        sheet = self.cells(key).worksheets[0]
        cells = {c.coordinate: c.value for row in sheet.iter_rows() for c in row if c.value not in (None, "")}
        self.assertEqual((cells["A1"], cells["B1"], cells["B2"]), ("Name", "Qty", 7.5))
        self.assertEqual(cells["A2"], "\u092d\u093e\u0930\u0924 & <b>x</b>")
        self.assertEqual((cells["B3"], cells["C3"]), ("last", "<img src=x>"))
        self.assertIn("2026", str(cells["C2"]))
        self.assertEqual({sheet[name].font.name for name in ("A1", "B2", "C301")}, {"Arial"})
        self.assertEqual((cells["C301"], cells["J500"]), (7, 1407))
        self.assertEqual(len([name for name in cells if int(name.lstrip("ABCDEFGHIJ")) > 300]), 1600)
        with self.assertRaises(ValueError):
            send("text", text="safe\n=1+1")
        with self.assertRaises(ValueError):
            self.api._sessions[key].send("cells", "<table></table>")

    def test_rows_writer_shaping(self):
        """Conjuncts are drawn joined: the engine's own page is narrower than the same letters kept apart."""
        from PIL import Image

        def width(text):
            key, send = self.begin("writer")
            send("font", text="Kohinoor Devanagari")
            send("size", x=48)
            reply = send("text", text=text)
            page = Image.open(io.BytesIO(base64.b64decode(reply["png"]))).convert("L").crop((120, 90, 900, 400))
            ink = page.point(lambda value: 255 if value < 128 else 0).getbbox()
            send("close")
            return ink[2] - ink[0]

        self.assertLess(width("\u0915\u094d\u0937"), width("\u0915\u094d\u200c\u0937") * 0.9)

    def test_rows_writer_pages(self):
        key, send = self.begin("writer", text="Body")
        send("paper", x=29700, y=21000)
        self.assertRegex(self.words(key), '<w:pgSz w:w="16838" w:h="1190[0-9]"')
        send("paper", x=21000, y=29700)
        self.assertRegex(self.words(key), '<w:pgSz w:w="1190[0-9]" w:h="16838"')
        send("key", text="End")
        send("endnote")
        send("text", text="A note at the end")
        self.assertIn("A note at the end", self.runs(self.part(key, "word/endnotes.xml")))
        send("jump", text="Body", x=0)
        send("key", text="End")
        send("pagebreak")
        reply = send("text", text="Second page")
        self.assertIn(
            'w:type="page"', self.words(key) + ('w:type="page"' if "pageBreakBefore" in self.words(key) else "")
        )
        self.assertGreater(reply["geometry"][5], 30000)
        for op in ("rectangle", "star", "heart"):
            send(op)
            send("key", text="Escape")
        self.assertGreaterEqual(self.words(key).count("<wps:wsp>"), 3)

    def test_rows_writer_lists_and_spacing(self):
        key, send = self.begin("writer", text="One\nTwo")
        send("all")
        send("bullets")
        self.assertIn("<w:numPr>", self.words(key))
        self.assertIn('w:val="bullet"', self.part(key, "word/numbering.xml"))
        send("all")
        send("numbers")
        self.assertIn('w:val="decimal"', self.part(key, "word/numbering.xml"))
        before = re.findall(r'w:after="(\d+)"', self.words(key))
        send("all")
        send("paragraphmore")
        self.assertNotEqual(before, re.findall(r'w:after="(\d+)"', self.words(key)))
        for op, value in (("right", "(?:right|end)"), ("left", "(?:left|start)")):
            send("all")
            send(op)
            self.assertRegex(self.words(key), f'<w:jc w:val="{value}"/>')
        send("all")
        send("subscript")
        self.assertIn('w:val="subscript"', self.words(key))

    def test_rows_print_and_preview(self):
        from unittest.mock import patch

        from engine import pdf_views
        from engine.pdf_service import PdfService

        key, send = self.begin("writer", text="Page one")
        printed = []
        with patch.object(self.api, "print_pdf", lambda payload: printed.append(payload) or True):
            self.assertEqual(send("print")["result"], "ok")
        self.assertTrue(printed[0].startswith(b"%PDF"))
        folder = self.folder / "pdf"
        folder.mkdir(mode=0o700)
        service = PdfService(folder)
        service.enabled = True
        with patch.object(pdf_views, "_service", service):
            reply = send("preview", x=0)
            self.assertEqual((reply["result"], reply["pages"], reply["page"]), ("ok", 1, 0))
            self.assertEqual(send("preview", x=50)["page"], 0)
        self.assertTrue(base64.b64decode(reply["png"]).startswith(b"\x89PNG"))

    def test_rows_sheet_functions(self):
        key, send = self.begin("sheets", text="North\t10\t2026-01-15\nSouth\t20\t2026-02-15\nNorth\t30\t2026-03-15")
        wanted = (
            ('=SUMIFS(B1:B3,A1:A3,"North",B1:B3,">10")', 30),
            ('=COUNTIFS(A1:A3,"North",B1:B3,">5")', 2),
            ("=HLOOKUP(10,B1:B3,3,FALSE)", 30),
            ('=MATCH("South",A1:A3,0)', 2),
            ('=UPPER("abc")&MID("hello",2,3)', "ABCell"),
            ('=LEN(TRIM("  a b "))', 3),
            ('=TEXT(EDATE(DATE(2026,1,31),1),"yyyy-mm-dd")', "2026-02-28"),
            ("=WEEKDAY(DATE(2026,12,31))", 5),
            ("=ROUND(PMT(0.01,12,-1000),2)", 88.85),
            ("=ROUND(FV(0.05,2,0,-100),2)", 110.25),
            ("=ROUND(NPV(0.1,110,121),2)", 200),
            ("=AND(TRUE,NOT(FALSE))", True),
            ("=OR(1>2,2>1)", True),
            ("=XOR(TRUE,TRUE)", False),
        )
        for row, (text, _) in enumerate(wanted, 1):
            send("goto", text=f"E{row}")
            self.assertEqual(send("formula", text=text)["result"], "ok", text)
        sheet = self.cells(key).active
        for row, (text, value) in enumerate(wanted, 1):
            self.assertEqual(sheet[f"E{row}"].value, value, text)

    def test_rows_sheet_formats(self):
        key, send = self.begin("sheets", text="1234.5\t0.25\t46000.5\nlong text that needs several lines\tx\ty")
        for cell, op, mark in (
            ("A1", "currency", r"[\u20b9$]"),
            ("B1", "percent", "%"),
            ("C1", "dateformat", "[dDyY]"),
            ("C2", "timeformat", "[hH]"),
        ):
            send("goto", text=cell)
            send(op)
            self.assertRegex(self.cells(key).active[cell].number_format, mark, op)
        send("goto", text="A2")
        send("wrap")
        send("fitrows")
        sheet = self.cells(key).active
        self.assertTrue(sheet["A2"].alignment.wrap_text)
        self.assertGreater(sheet.row_dimensions[2].height, 20)
        send("fitcolumns")
        self.assertGreater(self.cells(key).active.column_dimensions["A"].width, 11)
        send("goto", text="A4:C4")
        send("merge")
        sheet = self.cells(key).active
        self.assertIn("A4:C4", [str(item) for item in sheet.merged_cells.ranges])
        self.assertEqual(sheet["A4"].alignment.horizontal, "center")

    def test_rows_sheet_sort_and_headers(self):
        key, send = self.begin("sheets", text="b\nc\na")
        for op, order in (("sortup", "abc"), ("sortdown", "cba")):
            send("goto", text="A1:A3")
            send(op)
            sheet = self.cells(key).active
            self.assertEqual("".join(sheet[f"A{row}"].value for row in (1, 2, 3)), order)
        reply = send("view")
        self.assertEqual([name for name, _ in reply["headers"]["rows"]][1:4], ["1", "2", "3"])
        self.assertEqual([name for name, _ in reply["headers"]["columns"]][1:4], ["A", "B", "C"])

    def test_rows_slides(self):
        from PIL import Image

        key, send = self.begin("slides", text="One\nfirst\fTwo\nsecond")
        self.assertEqual(send("part", x=1)["geometry"][4], 1)
        self.assertEqual(send("newslide")["geometry"][3], 3)
        for layout in (0, 1, 3, 19, 20):
            self.assertEqual(send("layout", x=layout)["result"], "ok")
        self.assertEqual(send("delete")["geometry"][3], 2)
        send("part", x=0)
        for op in ("rectangle", "ellipse"):
            send(op)
        first = send("objectleft")["geometry"][10]
        self.assertLess(first, send("objectright")["geometry"][10])
        send("line")
        send("all")
        self.assertEqual(send("group")["result"], "ok")
        xml = self.part(key, "ppt/slides/slide1.xml")
        self.assertIn("<p:grpSp>", xml)
        send("ungroup")
        self.assertNotIn("<p:grpSp>", self.part(key, "ppt/slides/slide1.xml"))
        out = io.BytesIO()
        Image.new("RGB", (40, 30), "red").save(out, "PNG")
        self.api._sessions[key].send("image", image=out.getvalue())
        with self.exported(key) as file:
            self.assertTrue(any(name.startswith("ppt/media/") for name in file.namelist()))

    def chart_marks(self, xml, element, title):
        self.assertIn(f"<c:{element}>", xml)
        self.assertIn(title, xml)
        self.assertIn("<c:legend>", xml)
        self.assertRegex(xml, '<c:showVal val="(1|true)"')
        self.assertIn("4F81BD", xml.upper())  # the second set of colours

    def charts(self, kinds):
        """The engine keeps the kind, title, legend, labels and colours after it has opened and written the chart."""
        for kind, element in kinds:
            key, send = self.begin("sheets", text="1\t10\t4\n2\t20\t6\n3\t15\t9")
            send("goto", text="A1:C3")
            self.assertEqual(send("chartof", x=kind, y=1, width=3, text="Sales 2026")["result"], "ok")
            with self.exported(key) as file:
                name = next(name for name in file.namelist() if name.startswith("xl/charts/chart"))
                xml = file.read(name).decode()
            self.chart_marks(xml, element, "Sales 2026")
            if kind < 2:
                self.assertIn(f'<c:barDir val="{("col", "bar")[kind]}"/>', xml)
            send("close")

    def test_rows_charts_bars(self):
        self.charts([(0, "barChart"), (1, "barChart"), (2, "lineChart")])

    def test_rows_charts_others(self):
        self.charts([(3, "pieChart"), (4, "areaChart"), (5, "scatterChart")])

    def test_rows_slide_objects(self):
        from PIL import Image

        key, send = self.begin("slides", text="One\nfirst")
        icons = ("heart", "smiley", "sun", "moon", "lightning", "cloud")
        for op in icons:
            send(op)
            send("key", text="Escape")
        xml = self.part(key, "ppt/slides/slide1.xml")
        # The engine writes some of its icons as outlines instead of by name.
        drawn = xml.count("<a:custGeom>") + len(re.findall('prst="(?!rect)', xml))
        self.assertEqual(drawn, len(icons))
        out = io.BytesIO()
        Image.new("RGB", (40, 30), "red").save(out, "PNG")
        self.api._sessions[key].send("image", image=out.getvalue())
        self.assertEqual(send("place", x=1000, y=1000, width=8000, height=6000, text="0")["result"], "ok")
        picture = self.part(key, "ppt/slides/slide1.xml").split("<p:pic>")[1]
        self.assertRegex(picture, '<a:ext cx="50[78][0-9]{4}" cy="38[01][0-9]{4}"')

    def test_rows_select_all_after_a_line(self):
        """A line that was just drawn kept the selection to itself, so Group did nothing."""
        key, send = self.begin("slides", text="One\nfirst")
        send("rectangle")
        send("line")
        send("all")
        send("group")
        self.assertIn("<p:grpSp>", self.part(key, "ppt/slides/slide1.xml"))


# The tests of the parent class run from their own file.
for _name in [name for name in dir(ToolTests) if name.startswith("test_")]:
    setattr(EditorRowTests, _name, None)
del ToolTests
