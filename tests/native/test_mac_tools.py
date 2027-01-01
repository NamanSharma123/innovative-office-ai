"""Editor tools of Writer, Sheets and Slides against the real engine of a self-contained app (IOAI_TEST_BUNDLE)."""

import base64
import io
import os
import re
import sys
import unittest
import wave
import zipfile

from tests.native.test_mac_ribbon import RibbonBase


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires local Apple bundle")
class ToolTests(RibbonBase):
    def part(self, key, name):
        with self.exported(key) as file:
            return file.read(name).decode()

    def words(self, key):
        return self.part(key, "word/document.xml")

    def cells(self, key):
        """What a reader of the saved workbook sees: address to value, with the results of formulas."""
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(self.api._export(self.api._sessions[key])), data_only=True)
        return book

    def accepted(self, key, kind):
        """The file passes the same check as a recovery copy, so autosave and reopening go on working."""
        from engine.validator import validate_file

        path = self.folder / ("check" + self.api.office.EXT[kind])
        path.write_bytes(self.api._export(self.api._sessions[key]))
        result = validate_file(path)
        self.assertTrue(result.accepted, result.findings)

    # ---- Writer ----

    def test_writer_text_and_paragraph_looks(self):
        key, send = self.begin("writer", text="Alpha beta")
        for op, extra, mark in (
            ("spacing", {"x": 3}, r'<w:spacing w:val="20"/>'),
            ("strike", {}, r"<w:strike"),
            ("color", {"x": 2}, r'w:color w:val="AD2525"'),
            ("shade", {"x": 8}, r'<w:shd [^>]*w:fill="D9D9D9"'),
            ("center", {}, r'<w:jc w:val="center"'),
            ("justify", {}, r'<w:jc w:val="both"'),
            ("double", {}, r'<w:spacing [^>]*w:line="480"'),
            ("indent", {}, r"<w:ind "),
            ("superscript", {}, r'<w:vertAlign w:val="superscript"'),
        ):
            send("all")
            self.assertEqual(send(op, **extra)["result"], "ok", op)
            self.assertRegex(self.words(key), mark, op)
        send("all")
        send("clearformat")
        self.assertNotRegex(self.words(key), 'w:val="AD2525"')

    def test_writer_lists_have_levels(self):
        key, send = self.begin("writer", text="One\nTwo")
        send("all")
        send("numbers")
        send("demote")
        self.assertIn('<w:ilvl w:val="1"/>', self.words(key))
        send("all")
        send("promote")
        self.assertIn('<w:ilvl w:val="0"/>', self.words(key))

    def test_writer_links_equations_and_text_boxes(self):
        key, send = self.begin("writer", text="Start ")
        send("link", text="Our page\nhttps://example.com/a?b=1")
        with self.exported(key) as file:
            self.assertIn("<w:hyperlink", file.read("word/document.xml").decode())
            self.assertIn("https://example.com/a?b=1", file.read("word/_rels/document.xml.rels").decode())
        send("key", text="End")
        send("equation", text="a over b + sqrt{x}")
        xml = self.words(key)
        self.assertIn("<m:oMath", xml)
        self.assertIn("<m:rad>", xml)
        send("boxed", text="A note in a frame")
        xml = self.words(key)
        self.assertRegex(xml, "framePr|txbxContent")
        self.assertIn("A note in a frame", re.sub("<[^>]+>", "", xml))
        self.accepted(key, "writer")
        for bad in ("Site\njavascript:alert(1)", "Site\nfile:///etc/passwd", "Site\nhttps://user@host/"):
            with self.assertRaises(ValueError):
                send("link", text=bad)

    def test_writer_sections_and_columns(self):
        key, send = self.begin("writer", text="One")
        send("key", text="End")
        send("section")
        send("text", text="In columns")
        self.assertGreaterEqual(self.words(key).count("<w:sectPr"), 2)
        send("columnsection", x=2)
        self.assertRegex(self.words(key), r'<w:cols [^>]*w:num="2"')

    def test_writer_borders_and_page_look(self):
        key, send = self.begin("writer", text="First line\nSecond line")
        send("all")
        self.assertTrue(send("paraborder", x=1)["rebuilt"])
        xml = self.words(key)
        self.assertIn("<w:pBdr>", xml)
        self.assertNotIn("ioai_here", xml)
        send("pageborder", x=1)
        send("pagecolour", x=9)
        xml = self.words(key)
        self.assertIn("<w:pgBorders", xml)
        self.assertIn('<w:background w:color="BFD7F5"', xml)
        self.assertIn("Second line", xml)
        self.accepted(key, "writer")

    def test_writer_contents_and_navigation(self):
        key, send = self.begin("writer")
        self.assertEqual(send("toc")["result"], "no_headings")
        for index, name in enumerate(("Budget", "Staff", "Budget")):
            send("style", text="Heading 1")
            send("text", text=name)
            send("key", text="Enter")
            send("style", text="Standard")
            send("text", text=f"Body {index} about the budget")
            if index < 2:
                send("pagebreak")
        found = send("outline")["headings"]
        self.assertEqual(
            [(item["text"], item["level"]) for item in found], [("Budget", 1), ("Staff", 1), ("Budget", 1)]
        )
        self.assertEqual(found[2]["skip"], 3)
        reply = send("jump", text="Budget", x=found[2]["skip"])
        self.assertGreater(reply["geometry"][2], 16000, "the third page is in view")
        send("jump", text="Budget", x=0)
        send("key", text="Home")
        self.assertTrue(send("toc")["rebuilt"])
        xml = self.words(key)
        self.assertIn("TOC", xml)
        text = re.sub("<[^>]+>", " ", xml)
        self.assertGreaterEqual(text.count("Staff"), 2, "the list names the heading")

    def test_writer_spelling_is_local(self):
        key, send = self.begin("writer", text="This sentense has a mistake and a sentense twice.")
        words = send("spelling", text="en")["words"]
        self.assertEqual((words[0]["word"], words[0]["count"]), ("sentense", 2))
        self.assertIn("sentence", words[0]["guesses"])
        send("replace", text="sentense\nsentence")
        self.assertEqual(send("spelling", text="en")["words"], [])
        with self.assertRaises(ValueError):
            send("spelling", text="xx")

    def test_writer_painter_copies_a_look(self):
        key, send = self.begin("writer", text="Bold\nplain")
        send("jump", text="Bold", x=0)
        send("bold")
        box = self.api._sessions[key].send("find", "plain")["geometry"][10:14]
        send("jump", text="Bold", x=0)
        send("painter")
        x, y, wide, high = box
        send("drag", x=x, y=y + high // 2, width=x + wide, height=y + high // 2)
        xml = self.words(key)
        self.assertRegex(xml[: xml.index("plain")].rsplit("<w:r>", 1)[1], "<w:b")

    # ---- Files ----

    def test_save_same_file_copy_and_rename(self):
        key, send = self.begin("writer", text="one")
        first, second = self.folder / "first.docx", self.folder / "copy.docx"
        self.assertEqual(send("savesame")["result"], "no_file")
        self.pickers.set_save_picker(lambda _suffix, *_: str(first))
        send("save")
        send("text", text="more ")
        self.assertEqual(self.api.unsaved(), 1)
        self.assertEqual(send("savesame")["result"], "ok")
        self.assertEqual(self.api.unsaved(), 0)
        self.assertIn("more", zipfile.ZipFile(first).read("word/document.xml").decode())
        self.pickers.set_save_picker(lambda _suffix, *_: str(second))
        send("text", text="later ")
        self.assertEqual(send("savecopy", text="copy")["name"], "copy.docx")
        self.assertEqual(self.api.unsaved(), 1, "a copy is not the document")
        self.assertEqual(send("renamefile", text="copy")["result"], "name_taken")
        self.assertEqual(send("renamefile", text="report")["name"], "report.docx")
        self.assertFalse(first.exists())
        self.assertEqual(send("savesame")["result"], "ok")
        report = self.folder / "report.docx"
        report.write_bytes(b"someone else's")
        self.assertEqual(send("savesame")["result"], "changed_outside")
        self.assertEqual(report.read_bytes(), b"someone else's")

    def other_formats(self, kind, text, wanted):
        key, send = self.begin(kind, text=text)
        for choice, ending in enumerate(self.api.OTHERS[kind]):
            target = self.folder / f"file{ending}"
            self.pickers.set_save_picker(lambda _suffix, *_, target=target: str(target))
            self.assertEqual(send("export", x=choice)["result"], "ok", ending)
            self.pickers.set_signed_picker(lambda _suffix, target=target: str(target))
            form = self.api.LiveInput(data={"kind": kind, "operation": "resume", "text": ending})
            self.assertTrue(form.is_valid(), form.errors)
            reply = self.api.dispatch(form.validated_data)
            self.assertEqual(reply["result"], "ok", ending)
            again = self.api._sessions[reply["document"]]
            with zipfile.ZipFile(io.BytesIO(self.api._export(again))) as file:
                self.assertIn(
                    wanted, "".join(file.read(name).decode() for name in file.namelist() if name.endswith("xml"))
                )
            self.api._sessions.pop(reply["document"]).close()
            target.write_bytes(target.read_bytes() + b" ")
            self.assertEqual(self.api.dispatch(form.validated_data)["result"], "unknown", ending)

    def test_writer_other_formats(self):
        self.other_formats(
            "writer", "Namaste \u0928\u092e\u0938\u094d\u0924\u0947", "\u0928\u092e\u0938\u094d\u0924\u0947"
        )

    def test_sheets_other_formats(self):
        self.other_formats("sheets", "Name\tCity\nAsha\tPune", "Pune")

    def test_slides_other_formats(self):
        self.other_formats("slides", "Title\nbody\fNext\nmore", "more")

    # ---- Sheets ----

    def test_sheet_formulas_and_names(self):
        key, send = self.begin("sheets", text="Item\tQty\tRate\nPen\t10\t5\nBook\t3\t40\nBag\t1\t500")
        for where, text, expected in (
            ("E1", "=SUM(B2:B4)", 14),
            ("E2", '=IF(B2>5,"many","few")', "many"),
            ("E3", '=IFS(B3>5,"A",B3>2,"B")', "B"),
            ("E4", '=XLOOKUP("Bag",A2:A4,C2:C4)', 500),
            ("E5", '=VLOOKUP("Pen",A2:C4,3,FALSE)', 5),
            ("E6", '=INDEX(C2:C4,MATCH("Book",A2:A4,0))', 40),
            ("E7", '=SUMIF(B2:B4,">2",C2:C4)', 45),
            ("E8", '=COUNTIF(B2:B4,">2")', 2),
            ("E9", "=ROUND(AVERAGE(B2:B4),2)", 4.67),
            ("E10", '=LEFT("Hindi",2)&"!"', "Hi!"),
            ("E11", "=YEAR(DATE(2026,12,31))", 2026),
            ("E12", "=IFERROR(1/0,0)", 0),
            ("E13", "=MAX(C2:C4)-MIN(C2:C4)", 495),
            ("E14", "=SUMPRODUCT(B2:B4,C2:C4)", 670),
            ("E15", '=TEXTJOIN(",",TRUE,A2:A4)', "Pen,Book,Bag"),
        ):
            send("goto", text=where)
            self.assertEqual(send("formula", text=text)["result"], "ok", text)
            self.assertEqual(self.cells(key).active[where].value, expected, text)
        send("goto", text="B2:B4")
        self.assertEqual(send("nameit", text="quantities")["result"], "ok")
        send("goto", text="G1")
        send("formula", text="=SUM(quantities)*2")
        book = self.cells(key)
        self.assertEqual(book.active["G1"].value, 28)
        self.assertIn("quantities", book.defined_names)
        for bad in ('=WEBSERVICE("http://x")', "=SUM('file:///a'#x.A1)", "=unknown+1", "=SUM(A1"):
            with self.assertRaises(ValueError):
                send("formula", text=bad)

    def test_sheet_fills_sizes_and_order(self):
        key, send = self.begin("sheets", text="1\n\n\n\nMonday")
        send("goto", text="A1:A4")
        send("fillseries", x=5)
        send("goto", text="A5")
        send("autofill", text="A7")
        send("goto", text="C1")
        send("text", text="same")
        send("goto", text="C1:C3")
        send("filldown")
        send("goto", text="C1:E1")
        send("fillright")
        send("goto", text="C1")
        send("rowheight", x=2000)
        send("colwidth", x=6000)
        sheet = self.cells(key).active
        self.assertEqual(
            [sheet[f"A{row}"].value for row in range(1, 8)], [1, 6, 11, 16, "Monday", "Tuesday", "Wednesday"]
        )
        self.assertEqual((sheet["C3"].value, sheet["E1"].value), ("same", "same"))
        self.assertAlmostEqual(sheet.row_dimensions[1].height, 56.7, delta=1)
        self.assertGreater(sheet.column_dimensions["C"].width, 25)
        send("addsheet", text="Second", x=1)
        send("movesheet", x=1)
        self.assertEqual(self.cells(key).sheetnames[0], "Second")

    def test_sheet_name_box_and_split_view(self):
        key, send = self.begin("sheets", text="\n".join(str(number) for number in range(1, 201)))
        reply = send("goto", text="A150")
        self.assertGreater(reply["geometry"][2], 9000)
        place = reply["geometry"][2]
        top = send("peek", x=0, y=0)
        rows = [text for text, _ in top["headers"]["rows"]]
        self.assertIn("1", rows)
        self.assertNotIn("150", rows)
        self.assertEqual(top["geometry"][2], place, "the main view stays")
        self.assertEqual(self.api._sessions[key].chosen(), "A150")
        for bad in ("A0", "ZZZZ1", "A1048577", "Sheet1!A1"):
            with self.assertRaises(ValueError):
                send("goto", text=bad)

    def test_sheet_rules_and_validation(self):
        key, send = self.begin("sheets", text="5\n50\n500")
        send("goto", text="A1:A3")
        for choice, value in ((0, "40"), (4, ""), (5, ""), (6, "")):
            self.assertEqual(send("rule", x=choice, text=value)["result"], "ok", choice)
        xml = self.part(key, "xl/worksheets/sheet1.xml")
        for mark in ('operator="greaterThan"', "duplicateValues", "<colorScale>", "<dataBar"):
            self.assertIn(mark, xml)
        send("goto", text="B1:B3")
        send("validation", x=1, text="Yes, No")
        send("goto", text="B2")
        self.assertEqual(send("choices")["choices"], ["Yes", "No"])
        self.assertEqual(send("text", text="Maybe")["result"], "not_allowed")
        self.assertEqual(send("text", text="yes")["result"], "ok")
        send("rule", x=7)
        self.assertNotIn("<conditionalFormatting", self.part(key, "xl/worksheets/sheet1.xml"))
        self.accepted(key, "sheets")

    def test_sheet_protection(self):
        key, send = self.begin("sheets", text="1\t2")
        send("protect", x=1)
        self.assertIn("<sheetProtection", self.part(key, "xl/worksheets/sheet1.xml"))
        send("goto", text="A1")
        self.assertEqual(send("text", text="9")["result"], "protected")
        self.assertEqual(send("key", text="Delete")["result"], "protected")
        self.assertEqual(send("key", text="ArrowDown")["result"], "ok")
        self.assertEqual(self.cells(key).active["A1"].value, 1, "a protected cell keeps its value")
        self.assertEqual(send("rule", x=4)["result"], "protected")
        send("protect", x=0)
        send("goto", text="A1")
        send("text", text="9")
        self.assertEqual(self.cells(key).active["A1"].value, 9)

    def test_sheet_pivot_and_chart(self):
        key, send = self.begin(
            "sheets", text="Region\tItem\tSales\nEast\tPen\t10\nWest\tPen\t20\nEast\tBook\t5\nWest\tBook\t7"
        )
        send("goto", text="A1:C5")
        self.assertEqual(send("headings")["headings"], ["Region", "Item", "Sales"])
        self.assertEqual(send("chartof", x=0, y=1, width=3, text="Sales")["result"], "ok")
        send("goto", text="A1:C5")
        self.assertEqual(send("pivot", x=0, y=2, width=2, height=0)["result"], "ok")
        with self.exported(key) as file:
            names = file.namelist()
        self.assertTrue(any("pivotTables/" in name for name in names))
        self.assertTrue(any("charts/chart" in name for name in names))
        values = [cell.value for row in self.cells(key).active.iter_rows() for cell in row]
        self.assertIn(42, values, "the total of the summary")
        self.assertIn(15, values, "East")
        self.accepted(key, "sheets")

    def test_sheet_rows_text_and_examples(self):
        key, send = self.begin("sheets", text="Asha Rao\tx\nRavi Sen\ty\nAsha Rao\tx\nMeera Das\tz")
        send("goto", text="A1:B4")
        self.assertEqual(send("dedupe")["count"], 1)
        send("goto", text="A1:B3")
        self.assertEqual(send("hiderows", text="B\tequal\ty")["result"], "ok")
        rows = self.cells(key).active.row_dimensions
        self.assertTrue(rows[3].hidden and not rows[2].hidden)
        send("hiderows", text="")
        self.assertFalse(self.cells(key).active.row_dimensions[3].hidden)
        send("goto", text="C1")
        send("text", text="Rao, Asha")
        send("goto", text="C1:C3")
        self.assertEqual(send("filllike")["count"], 2)
        self.assertEqual(self.cells(key).active["C3"].value, "Das, Meera")
        send("goto", text="C1:C3")
        self.assertEqual(send("splittext", x=0)["result"], "ok")
        self.assertEqual(self.cells(key).active["D3"].value.strip(), "Meera")

    # ---- Slides ----

    def test_slide_looks(self):
        key, send = self.begin("slides", text="One\nfirst\fTwo\nsecond")
        self.assertEqual(send("dress", x=2, y=2)["result"], "ok")
        send("part", x=1)
        reply = send("background", x=9, y=0)
        self.assertEqual(reply["geometry"][4], 1)
        send("slidenumbers", x=1)
        send("master", text="Quarterly review", x=1)
        with self.exported(key) as file:
            first, second = (file.read(f"ppt/slides/slide{n}.xml").decode() for n in (1, 2))
            shared = "".join(
                file.read(name).decode()
                for name in file.namelist()
                if re.match("ppt/slide(Masters|Layouts)/s", name) and name.endswith("xml")
            )
        self.assertIn("14213D", first)
        self.assertIn("BFD7F5", second)
        self.assertIn("Georgia", first)
        self.assertIn('type="slidenum"', second)
        self.assertIn("Quarterly review", shared)
        self.accepted(key, "slides")

    def test_slide_objects_move_and_turn(self):
        key, send = self.begin("slides", text="One\nfirst")
        send("rectangle")
        place = send("object")["place"]
        self.assertEqual(place[4], 0)
        self.assertEqual(send("place", x=2000, y=3000, width=2400, height=1200, text="30")["result"], "ok")
        xml = self.part(key, "ppt/slides/slide1.xml")
        self.assertIn('rot="1800000"', xml)
        with self.assertRaises(ValueError):
            send("place", x=2000, y=3000, width=2400, height=1200, text="0")  # nothing is selected now

    def test_slide_notes_timing_and_sections(self):
        key, send = self.begin("slides", text="One\nfirst\fTwo\nsecond\fThree\nthird")
        send("part", x=1)
        send("notes", text="Speak slowly\n\u0927\u0940\u0930\u0947")
        send("timing", x=8, y=1)
        send("sections", x=1, text="Middle")
        send("text", text="x")
        found = send("effects")["effects"]
        self.assertEqual(found[1]["notes"], "Speak slowly\n\u0927\u0940\u0930\u0947")
        self.assertEqual([item["seconds"] for item in found], [8, 8, 8])
        self.assertEqual([item["section"] for item in found], ["", "Middle", ""])
        send("part", x=0)
        send("newslide")
        self.assertEqual([item["section"] for item in send("effects")["effects"]], ["", "", "Middle", ""])
        self.pickers.set_save_picker(lambda _suffix, *_: str(self.folder / "talk.pptx"))
        send("save")
        payload = (self.folder / "talk.pptx").read_bytes()
        from pptx import Presentation

        from engine import mac_slides

        self.assertEqual(mac_slides.read_sections(payload), ["Start", "", "Middle", ""])
        deck = Presentation(io.BytesIO(payload))
        self.assertIn("Speak slowly", deck.slides[2].notes_slide.notes_text_frame.text)
        self.accepted(key, "slides")

    def test_slide_charts_and_recordings(self):
        key, send = self.begin("slides", text="One\nfirst")
        send("chartof", text="Sales\n\tNorth\tSouth\n2025\t4\t5\n2026\t7\t3", x=0, y=0, width=1)
        with self.exported(key) as file:
            self.assertTrue(any("charts/chart" in name for name in file.namelist()))
        sound = io.BytesIO()
        with wave.open(sound, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(bytes(1600))
        source = self.folder / "hello.wav"
        source.write_bytes(sound.getvalue())
        self.pickers.set_media_picker(lambda: str(source))
        self.addCleanup(self.pickers.set_media_picker, None)
        self.assertEqual(send("media")["result"], "ok")
        self.assertEqual(send("effects")["effects"][0]["recordings"], ["wav"])
        reply = send("recording", x=0, y=0)
        self.assertEqual(reply["type"], "audio/wav")
        self.assertEqual(base64.b64decode(reply["data"]), sound.getvalue())
        self.accepted(key, "slides")
        source.write_bytes(b"not a sound")
        with self.assertRaises(ValueError):
            send("media")

    def test_slide_order_and_connector(self):
        key, send = self.begin("slides", text="One\nfirst")
        send("rectangle")
        for op in ("backward", "forward", "back", "front"):
            self.assertEqual(send(op)["result"], "ok")
        send("key", text="Escape")
        send("connector")
        send("sun")
        xml = self.part(key, "ppt/slides/slide1.xml")
        self.assertRegex(xml, "<p:cxnSp>|Connector")
        self.assertIn('prst="sun"', xml)
