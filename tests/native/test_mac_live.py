"""Synthetic Apple Silicon interactive sessions. Use IOAI_TEST_BUNDLE pointing to a self-contained app."""
import io
import os
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from tests.native import office_engine


@unittest.skipUnless(office_engine.AVAILABLE, office_engine.NEEDED)
class LiveTests(unittest.TestCase):
    def setUp(self):
        import django

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        django.setup()
        from engine import mac_live

        self.api = mac_live
        helper, engine = office_engine.paths()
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

    def test_a_person_sees_the_document(self):
        """The picture of each kind: words on a light page. On Windows a worksheet was once drawn black."""
        import base64

        from PIL import Image

        for kind in ("writer", "sheets", "slides"):
            with self.subTest(kind):
                session = self.api.Session(kind, "Title\nReport\nTotal", 0, "plain")
                try:
                    seen = Image.open(io.BytesIO(base64.b64decode(session.send("view")["png"]))).convert("RGBA")
                finally:
                    session.close()
                page = Image.new("RGBA", seen.size, "white")
                page.alpha_composite(seen)
                shades = page.convert("L").histogram()
                dark, size = sum(shades[:64]), seen.width * seen.height
                self.assertGreater(dark, 50, "no words are drawn")
                self.assertLess(dark / size, 0.03, "too much of the picture is black")

    def test_reopen_and_duplicate_from_the_recent_list(self):
        """The real engine opens a listed file only while it is the file this Mac's editor saved."""
        import secrets
        import shutil
        import tempfile

        from django.test import override_settings

        from core import document_views
        from core.private_dirs import ensure_private_directory
        from engine import mac_checkpoints as copies
        from jobs import recent
        from jobs.database import configure, open_database
        from jobs.models import RecentFile

        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        open_database(ensure_private_directory(folder / "db"))
        self.addCleanup(configure, None)
        self.addCleanup(self.api.shutdown)
        self.enterContext(override_settings(IOAI_DATA_DIR=str(folder)))
        self.enterContext(patch.object(copies, "key", return_value=secrets.token_bytes(32)))
        office_engine.act_packaged(self)
        target = folder / "report.docx"
        document_views.set_save_picker(lambda _suffix: str(target))
        self.addCleanup(document_views.set_save_picker, None)

        def call(operation, **more):
            form = self.api.LiveInput(data={"kind": "writer", "operation": operation, **more})
            self.assertTrue(form.is_valid(), form.errors)
            return self.api.dispatch(form.validated_data)

        key = call("start")["document"]
        call("text", document=key, text="Reopen me")
        self.assertEqual(call("save", document=key)["name"], "report.docx")
        call("close", document=key)
        entry = RecentFile.objects.get(name="report.docx")
        self.assertIsNotNone(entry.created_at)
        self.assertIsNone(entry.last_opened_at)
        self.api._saved.clear()  # as after a restart: only the encrypted receipt is left

        reply = call("resume", recent=entry.pk)
        self.assertEqual((reply["result"], reply["name"]), ("ok", "report.docx"))
        self.assertTrue(reply["png"].startswith("iVBOR"))
        entry.refresh_from_db()
        self.assertIsNotNone(entry.last_opened_at)
        copy = folder / "again.docx"
        document_views.set_save_picker(lambda _suffix: str(copy))
        call("save", document=reply["document"])
        call("close", document=reply["document"])
        with zipfile.ZipFile(copy) as archive:
            self.assertIn("Reopen me", archive.read("word/document.xml").decode())

        twin = folder / "twin.docx"  # an exact duplicate opens too
        shutil.copyfile(target, twin)
        recent.record_export(twin)
        reply = call("resume", recent=RecentFile.objects.get(name="twin.docx").pk)
        self.assertEqual(reply["result"], "ok")
        call("close", document=reply["document"])

        with zipfile.ZipFile(target, "a") as archive:  # changed elsewhere: it stays closed
            archive.writestr("extra.txt", "x")
        self.assertEqual(call("resume", recent=entry.pk), {"result": "unknown"})
        sheet = folder / "other.xlsx"
        sheet.write_bytes(b"x")
        recent.record_export(sheet)
        from core.document_access import AccessError

        with self.assertRaises(AccessError):
            call("resume", recent=RecentFile.objects.get(name="other.xlsx").pk)
        with self.assertRaises(ValueError):
            call("resume", recent=999999)
        self.assertFalse(self.api._sessions)

    def packaged(self, folder):
        """Settings, database and key for calls that go through the service, with the packaged checker."""
        import secrets

        from django.test import override_settings

        from core.private_dirs import ensure_private_directory
        from engine import mac_checkpoints as copies
        from jobs.database import configure, open_database

        open_database(ensure_private_directory(folder / "db"))
        self.addCleanup(configure, None)
        self.addCleanup(self.api.shutdown)
        self.enterContext(override_settings(IOAI_DATA_DIR=str(folder)))
        secret = secrets.token_bytes(32)
        self.enterContext(patch.object(copies, "key", return_value=secret))
        office_engine.act_packaged(self)

        def call(kind, operation, **more):
            form = self.api.LiveInput(data={"kind": kind, "operation": operation, **more})
            self.assertTrue(form.is_valid(), form.errors)
            return self.api.dispatch(form.validated_data)

        return call, secret

    def test_two_documents_come_back_after_the_service_is_killed(self):
        """The service process is killed while it edits. A new one lists both copies and restores both."""
        import subprocess
        import tempfile
        import time

        import psutil

        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        python = sys.executable
        call, secret = self.packaged(folder)
        helper, engine = self.api.office.paths()
        child = """
import os, sys, time
from pathlib import Path
from unittest.mock import patch
import django
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
django.setup()
from django.test import override_settings
from engine import mac_checkpoints, mac_live
key = sys.stdin.buffer.read(32)
paths = (Path(sys.argv[2]), Path(sys.argv[3]))
def call(kind, operation, **more):
    form = mac_live.LiveInput(data={"kind": kind, "operation": operation, **more})
    assert form.is_valid(), form.errors
    return mac_live.dispatch(form.validated_data)
with override_settings(IOAI_DATA_DIR=sys.argv[1]), patch.object(mac_checkpoints, "key", return_value=key), \\
        patch.object(mac_live.office, "paths", return_value=paths):
    for kind, text in (("writer", "Unsaved letter"), ("sheets", "Unsaved figure")):
        document = call(kind, "start")["document"]
        call(kind, "text", document=document, text=text)
        assert call(kind, "checkpoint", document=document) == {"result": "ok"}
    assert mac_live.unsaved() == 2
    print("ready", flush=True)
    time.sleep(120)
"""
        said = self.enterContext((folder / "said.txt").open("wb"))
        process = subprocess.Popen(  # noqa: S603 - fixed test source and synthetic documents
            [python, "-c", child, str(folder), str(helper), str(engine)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=said,
        )
        self.addCleanup(process.stdout.close)
        try:
            process.stdin.write(secret)
            process.stdin.close()
            self.assertEqual(process.stdout.readline().strip(), b"ready", (folder / "said.txt").read_bytes()[-900:])
            editors = psutil.Process(process.pid).children(recursive=True)
            self.assertGreaterEqual(len(editors), 2)
        finally:
            process.kill()
            process.wait()
        psutil.wait_procs(editors, timeout=10)
        self.assertEqual([item for item in editors if item.is_running() and item.status() != "zombie"], [])

        copies = call("writer", "copies")["copies"]
        self.assertEqual({item["kind"] for item in copies}, {"writer", "sheets"})
        documents = {item["kind"]: item["document"] for item in copies}
        for kind, part, words in (("writer", "word/document.xml", "Unsaved letter"),
                                  ("sheets", "xl/sharedStrings.xml", "Unsaved figure")):
            reply = call(kind, "restore", document=documents[kind])
            self.assertEqual(reply["result"], "ok")
            session = self.api._sessions[reply["document"]]
            self.assertTrue(session.dirty)
            self.assertEqual(session.send("save")["result"], "ok")
            with zipfile.ZipFile(session.output("save")) as archive:
                self.assertIn(words, archive.read(part).decode())
        self.assertEqual((len(self.api._sessions), self.api.unsaved()), (2, 2))
        self.assertLess(time.time() - copies[0]["modified"] / 1000, 300)

    def test_an_earlier_version_is_restored_by_the_engine(self):
        import tempfile

        from engine import mac_checkpoints as copies

        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        call, _ = self.packaged(folder)
        self.enterContext(patch.object(copies, "VERSION_GAP_SECONDS", 0))
        document = call("writer", "start")["document"]
        for words in ("First", " Second"):
            call("writer", "text", document=document, text=words)
            self.assertEqual(call("writer", "checkpoint", document=document)["result"], "ok")
        call("writer", "close", document=document)
        copy, = call("writer", "copies")["copies"]
        self.assertEqual(len(copy["versions"]), 1)
        reply = call("writer", "restore", document=copy["document"], version=copy["versions"][0])
        session = self.api._sessions[reply["document"]]
        session.send("save")
        with zipfile.ZipFile(session.output("save")) as archive:
            text = archive.read("word/document.xml").decode()
        self.assertIn("First", text)
        self.assertNotIn("Second", text)
        with self.assertRaises((OSError, ValueError)):
            call("writer", "restore", document=copy["document"], version=5)
        call("writer", "remove", document=copy["document"])
        self.assertEqual(call("writer", "copies")["copies"], [])

    def test_office_files_of_this_mac_become_pdf(self):
        """Word, Excel and PowerPoint files the editor saved are converted. A file it did not save is refused."""
        import tempfile

        from pypdf import PdfReader

        from core import document_views

        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        call, _ = self.packaged(folder)
        self.addCleanup(document_views.set_save_picker, None)
        self.addCleanup(document_views.set_signed_picker, None)
        for kind, suffix in (("writer", ".docx"), ("sheets", ".xlsx"), ("slides", ".pptx")):
            with self.subTest(kind=kind):
                source, target = folder / f"made{suffix}", folder / f"{kind}.pdf"
                document_views.set_save_picker(lambda _suffix, path=source: str(path))
                document_views.set_signed_picker(lambda _suffix, path=source: str(path))
                typed = {"text": "Quarterly figures"} if kind == "slides" else {}
                document = call(kind, "start", **typed)["document"]
                self.assertEqual(self.api.unsaved(), int(kind == "slides"))
                if kind != "slides":
                    call(kind, "text", document=document, text="Quarterly figures")
                self.assertEqual(self.api.unsaved(), 1)
                self.assertEqual(call(kind, "save", document=document)["result"], "ok")
                self.assertEqual(self.api.unsaved(), 0)
                call(kind, "close", document=document)
                self.api._saved.clear()
                document_views.set_save_picker(lambda _suffix, path=target: str(path))
                self.assertEqual(call(kind, "convert"), {"result": "ok", "name": target.name})
                self.assertIn("Quarterly figures", " ".join(PdfReader(target).pages[0].extract_text().split()))
        stranger = folder / "stranger.docx"
        stranger.write_bytes((folder / "made.docx").read_bytes() + b" ")
        document_views.set_signed_picker(lambda _suffix: str(stranger))
        document_views.set_save_picker(lambda _suffix: self.fail("asked where to save a refused file"))
        self.assertEqual(call("writer", "convert"), {"result": "unknown"})
        self.assertFalse(self.api._sessions)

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

    @unittest.skipUnless(sys.platform == "darwin", "the Mac's print dialog")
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

    def test_refuse_invalid_ribbon_arguments(self):
        cases = [
            ("writer", "highlight", "", 13), ("writer", "color", "", 12), ("writer", "shapefill", "", 12),
            ("writer", "columns", "", 0), ("writer", "columns", "", 4), ("writer", "track", "", 2),
            ("writer", "comment", " ", 0), ("writer", "comment", "x" * 501, 0), ("writer", "comment", "a\0b", 0),
            ("writer", "watermark", "", 0), ("writer", "watermark", "x" * 31, 0), ("writer", "watermark", "<b>", 0),
            ("writer", "paper", "", 29700), ("writer", "fill", "", 1), ("writer", "removesheet", "", 1),
            ("sheets", "borders", "", 3), ("sheets", "fill", "", 13), ("sheets", "renamesheet", "a/b", 1),
            ("sheets", "renamesheet", "Budget", 0), ("sheets", "removesheet", "", 31), ("sheets", "watermark", "x", 0),
            ("slides", "slidesize", "", 100), ("slides", "comment", "x", 0), ("slides", "shapefill", "", 12),
        ]
        for kind, op, text, number in cases:
            with self.subTest(op=op, text=text[:10], number=number), self.assertRaises(ValueError):
                self.api.encode(kind, op, text, [number, 0, 0, 0])

    def test_writer_ribbon(self):
        def edit(send):
            send("all")
            for op, box in (("highlight", [7, 0, 0, 0]), ("upper", None), ("onehalf", None), ("paragraphmore", None)):
                send(op, box=box)
            send("comment", "Check भारत")
            send("key", "Escape")
            send("key", "End")
            for op in ("footnote",):
                send(op)
            send("columns", box=[2, 0, 0, 0])
            page = send("paper", box=[29700, 21000, 0, 0])
            self.assertGreater(page["geometry"][0], page["geometry"][1])
            for op in ("footer", "tofooter", "pagenumber"):
                send(op)
            send("watermark", "DRAFT")
            send("track", box=[1, 0, 0, 0])

        with self.exercise("writer", "hello text", edit) as archive:
            xml = archive.read("word/document.xml").decode()
            for part in ('w:fill="FFF200"', "HELLO TEXT", 'w:line="360"', "w:commentReference", "w:footnoteReference",
                         'w:cols w:num="2"', 'w:w="16838" w:h="11906"'):
                self.assertIn(part, xml)
            self.assertIn("Check भारत", archive.read("word/comments.xml").decode())
            self.assertIn("w:trackRevisions", archive.read("word/settings.xml").decode())
            footers = [archive.read(n).decode() for n in archive.namelist() if n.startswith("word/footer")]
            headers = [archive.read(n).decode() for n in archive.namelist() if n.startswith("word/header")]
            self.assertTrue(any("PAGE" in footer for footer in footers))
            self.assertTrue(any("DRAFT" in header for header in headers))

    def test_writer_table_tools(self):
        def edit(send):
            send("table", box=[2, 2, 0, 0])
            for op in ("addrow", "rowabove", "addcolumn", "columnleft", "deleterow", "deletecolumn"):
                send(op)

        with self.exercise("writer", "", edit) as archive:
            xml = archive.read("word/document.xml").decode()
            self.assertEqual((xml.count("<w:tr>"), xml.count("<w:gridCol ")), (3, 3))

    def test_sheet_ribbon(self):
        def edit(send):
            send("drag", box=[500, 100, 3100, 640])
            for op, number in (("fill", 7), ("color", 2), ("borders", 1), ("middle", 0), ("thousands", 0)):
                send(op, box=[number, 0, 0, 0])
            send("click", box=[3000, 330, 1, 0])
            send("freeze")
            self.assertEqual(send("renamesheet", "Budget", box=[1, 0, 0, 0])["sheets"], ["Budget"])
            self.assertEqual(len(send("copysheet")["sheets"]), 2)
            with self.assertRaises(ValueError):
                send("renamesheet", "budget", box=[2, 0, 0, 0])
            self.assertEqual(send("removesheet", box=[2, 0, 0, 0])["sheets"], ["Budget"])
            with self.assertRaises(ValueError):
                send("removesheet", box=[1, 0, 0, 0])

        with self.exercise("sheets", "Item\tQty\nPen\t2000\nInk\t10", edit) as archive:
            styles = archive.read("xl/styles.xml").decode()
            for part in ("FFFFF200", "FFAD2525", 'style="thin"', 'vertical="center"', "#,##0"):
                self.assertIn(part, styles)
            self.assertIn('state="frozen"', archive.read("xl/worksheets/sheet1.xml").decode())

    def test_slide_ribbon(self):
        def edit(send):
            send("rectangle")
            send("shapefill", box=[2, 0, 0, 0])
            send("objectleft")
            send("key", "Escape")
            send("textbox")
            send("text", "Boxed भारत")
            send("key", "Escape")
            send("table", box=[3, 2, 0, 0])
            send("slidesize", box=[25400, 19050, 0, 0])

        with self.exercise("slides", "Title\nBody", edit) as archive:
            xml = archive.read("ppt/slides/slide1.xml").decode()
            for part in ('prst="rect"', "AD2525", "Boxed", "भारत", "<a:tbl>"):
                self.assertIn(part, xml)
            self.assertIn('cx="9144000" cy="6858000"', archive.read("ppt/presentation.xml").decode())

    def test_ribbon_documents_pass_the_recovery_check(self):
        """An autosave of a document made with these tools must be one that recovery accepts."""
        from engine import mac_checkpoints

        office_engine.act_packaged(self)
        steps = {
            "writer": [("table", "", [2, 2, 0, 0]), ("deletetable",), ("rectangle",), ("key", "Escape"), ("footer",),
                       ("tofooter",), ("pagenumber",), ("watermark", "DRAFT"), ("comment", "note"), ("key", "Escape"),
                       ("track", "", [1, 0, 0, 0]), ("text", "added")],
            "sheets": [("fill", "", [7, 0, 0, 0]), ("borders", "", [1, 0, 0, 0]), ("copysheet",),
                       ("renamesheet", "Budget", [1, 0, 0, 0])],
            "slides": [("star",), ("shapefill", "", [2, 0, 0, 0]), ("table", "", [2, 2, 0, 0]),
                       ("slidesize", "", [25400, 19050, 0, 0])],
        }
        for kind, actions in steps.items():
            with self.subTest(kind=kind):
                session = self.api.Session(kind, "Sample", 0, "plain")
                try:
                    session.send("view")
                    for action in actions:
                        self.assertEqual(session.send(*action)["result"], "ok")
                    self.assertEqual(session.send("save")["result"], "ok")
                    data = session.output("save").read_bytes()
                finally:
                    session.close()
                mac_checkpoints.validate(kind, data)

    def test_page_numbers_go_in_the_chosen_margin(self):
        landscape, small = [29700, 21000, 0, 0], [14800, 21000, 0, 0]
        for where, sizes in (("header", []), ("footer", []), ("footer", landscape), ("footer", small)):
            with self.subTest(where=where, sizes=sizes):
                def edit(send, where=where, sizes=sizes):
                    if sizes:
                        send("paper", box=sizes)
                    for op in (where, "to" + where, "pagenumber"):
                        send(op)

                with self.exercise("writer", "Body text", edit) as archive:
                    names = [name for name in archive.namelist() if name.startswith("word/" + where)]
                    margin = "".join(archive.read(name).decode() for name in names)
                    self.assertIn("PAGE", margin)
                    self.assertNotIn("PAGE", archive.read("word/document.xml").decode())
