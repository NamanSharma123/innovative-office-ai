"""Run real packaged workers, using synthetic files only, on an Apple Silicon build host."""

import os
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, NameObject

from jobs.parser_boundary import ParserBoundary
from jobs.registry import JobContext, JobFailed


@unittest.skipUnless(sys.platform == "darwin", "macOS worker test")
class NativeParsers(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        import django

        django.setup()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.boundary = ParserBoundary(self.root)
        if os.environ.get("IOAI_TEST_BUNDLE"):
            # Point the parent at the actual compiled executable and its payload.
            contents = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True) / "Contents"
            previous = vars(sys).copy()
            for name, value in (("executable", str(contents / "MacOS/Innovative Office AI")),
                                ("_MEIPASS", str(contents / "Frameworks")), ("frozen", True)):
                if name in previous:
                    self.addCleanup(setattr, sys, name, previous[name])
                else:
                    self.addCleanup(delattr, sys, name)
                setattr(sys, name, value)

    def context(self, **params):
        return JobContext(uuid.uuid4().hex, params, threading.Event(), lambda: False, lambda _: None)

    def test_boundary(self):
        self.assertTrue(self.boundary.verified(no_children=True))
        self.assertTrue(self.boundary.verified(no_children=False))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_pdf_merge_preview_reopen(self):
        from engine.pdf_service import PdfService

        service = PdfService(self.root, self.boundary)
        sources = []
        for width in (400, 500):
            pdf = PdfWriter()
            pdf.add_blank_page(width, 700)
            path = self.root / f"{width}.pdf"
            pdf.write(path)
            sources.append(str(path))
        target = self.root / "merged.pdf"
        ctx = self.context(operation="merge", inputs=sources, target=str(target), options={})
        self.assertEqual(service.job_kind().handler(ctx)["pages"], 2)
        self.assertEqual([page.mediabox.width for page in PdfReader(target).pages], [400, 500])
        self.assertTrue(service.look(target, 2)["png"].startswith("iVBOR"))
        broken = self.root / "broken.pdf"
        broken.write_bytes(b"broken")
        with self.assertRaises(JobFailed):
            service.look(broken)

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires the OCR bundle")
    def test_english_ocr(self):
        from engine.ocr_service import OcrService

        service = OcrService(self.root, self.root / "languages", self.boundary)
        self.assertIn("eng", service.languages())
        image = Image.new("RGB", (1100, 220), "white")
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 78)
        ImageDraw.Draw(image).text((60, 45), "OFFICE TEST 123", font=font, fill="black")
        path = self.root / "scan.png"
        image.save(path)
        ctx = self.context(image=str(path), language="eng", columns=False)
        self.assertEqual(service.job_kind().handler(ctx)["pages"], 1)
        self.assertEqual(service.result(ctx.job_id)["text"], "OFFICE TEST 123")

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires bundled Hindi OCR")
    def test_hindi_ocr(self):
        from engine.ocr_service import OcrService

        service = OcrService(self.root, Path(sys._MEIPASS) / "language-data", self.boundary)
        self.assertIn("hin", service.languages())
        image = Image.new("RGB", (1100, 220), "white")
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc", 84)
        ImageDraw.Draw(image).text((60, 35), "भारत सरकार", font=font, fill="black")
        path = self.root / "hindi.png"
        image.save(path)
        ctx = self.context(image=str(path), language="hin", columns=False)
        self.assertEqual(service.job_kind().handler(ctx)["pages"], 1)
        self.assertEqual(service.result(ctx.job_id)["text"].strip(), "भारत सरकार")

    LINES = ("The office is open on Monday.", "Please send the report today.", "Invoice number 48213 is paid.",
             "All files are kept offline.", "Meeting starts at ten.")

    def scan(self, hindi=""):
        image = Image.new("L", (1240, 900), "white")
        draw = ImageDraw.Draw(image)
        folder = "/System/Library/Fonts/Supplemental/"
        for row, line in enumerate(self.LINES):
            draw.text((90, 90 + row * 80), line, font=ImageFont.truetype(folder + "Arial.ttf", 44), fill=0)
        draw.text((90, 600), hindi, font=ImageFont.truetype(folder + "Devanagari Sangam MN.ttc", 64), fill=0)
        return image

    def read(self, source, language="eng", **options):
        from engine.ocr_service import OcrService

        service = OcrService(self.root, Path(sys._MEIPASS) / "language-data", self.boundary)
        if isinstance(source, Image.Image):
            path = self.root / f"{uuid.uuid4().hex}.png"
            source.save(path)
            source = path
        ctx = self.context(image=str(source), language=language, columns=False, **options)
        service.job_kind().handler(ctx)
        return service.result(ctx.job_id)

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires the OCR bundle")
    def test_ocr_of_turned_leaning_and_damaged_pages(self):
        import random

        page = self.scan()
        random.seed(1)
        speckled = page.copy()
        dots = speckled.load()
        for _ in range(40_000):
            dots[random.randrange(page.width), random.randrange(page.height)] = random.choice((0, 255))  # noqa: S311
        shadow = Image.linear_gradient("L").resize(page.size).point(lambda value: 40 + value * 0.6)
        pages = {f"turned {angle}": page.rotate(angle, expand=True, fillcolor=255) for angle in (90, 180, 270)}
        pages |= {f"leaning {angle}": page.rotate(angle, expand=True, fillcolor=255) for angle in (3, -6)}
        pages |= {"speckled": speckled, "pale": ImageChops.multiply(page.point(lambda v: 170 + v // 3), shadow)}
        for name, picture in pages.items():
            with self.subTest(page=name):
                found = self.read(picture)
                self.assertEqual([line for line in found["text"].splitlines() if line], list(self.LINES))
                self.assertGreater(found["confidence"], 85)

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires the OCR bundle")
    def test_ocr_region_and_confidence(self):
        page = self.scan()
        found = self.read(page, region={"left": 0, "top": 0.18, "width": 1, "height": 0.09})
        self.assertEqual(found["text"], self.LINES[1])
        blank = self.read(Image.new("L", (800, 800), "white"))
        self.assertEqual((blank["text"], blank["confidence"], blank["doubtful"]), ("", None, []))
        with self.assertRaisesRegex(JobFailed, "invalid_region"):
            self.read(page, region={"left": 0.9, "top": 0, "width": 0.5, "height": 1})

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires bundled Hindi OCR")
    def test_mixed_scanned_pdf_becomes_searchable(self):
        import pypdfium2

        hindi = "यह भारत सरकार का पत्र है"
        source, target = self.root / "scan.pdf", self.root / "searchable.pdf"
        self.scan(hindi).save(source, "PDF", save_all=True, append_images=[self.scan()], resolution=150)
        self.assertEqual(PdfReader(source).pages[0].extract_text(), "")
        found = self.read(source, "hin+eng", searchable=True, target=str(target))
        self.assertEqual(found["pages"], 2)
        self.assertIn(self.LINES[0], found["text"])
        self.assertIn("भारत सरकार", found["text"])
        document = pypdfium2.PdfDocument(target)
        self.assertEqual(len(document), 2)
        self.assertEqual([round(side) for side in document[0].get_size()], [595, 432])
        words = document[0].get_textpage()
        # Hindi text is found, and an English word lies where it is seen in the scan.
        self.assertIsNotNone(words.search("सरकार").get_next())
        self.assertIsNotNone(document[1].get_textpage().search("Meeting").get_next())
        hit = words.search("Invoice").get_next()
        words.count_rects()
        left, bottom, _, top = words.get_charbox(hit[0], loose=True)
        self.assertAlmostEqual(left, 90 * 72 / 150, delta=6)
        self.assertLess(bottom, 432 - 270 * 72 / 150)
        self.assertGreater(top, 432 - 300 * 72 / 150)
        # The added letters are invisible: without them the page looks exactly the same.
        bare = PdfWriter(clone_from=str(target))
        parts = bare.pages[0]["/Contents"]
        bare.pages[0][NameObject("/Contents")] = ArrayObject(list(parts)[:-1])
        bare.write(self.root / "bare.pdf")
        self.assertEqual(PdfReader(self.root / "bare.pdf").pages[0].extract_text(), "")
        pictures = [pypdfium2.PdfDocument(path)[0].render(scale=2).to_pil().convert("L")
                    for path in (target, self.root / "bare.pdf")]
        self.assertIsNone(ImageChops.difference(*pictures).getbbox())
        self.assertLess(pictures[0].getextrema()[0], 60)

    def test_pdf_tools_in_the_protected_worker(self):
        """Hindi watermark, password, note, batch and print copy: the worker's container allows what each one needs."""
        from unittest.mock import Mock

        from engine.pdf_service import PdfService

        service = PdfService(self.root, self.boundary)
        pdf = PdfWriter()
        pdf.add_blank_page(400, 700)
        source = self.root / "plain.pdf"
        pdf.write(source)

        def run(operation, *files, private=None, suffix=".pdf", **options):
            queue, target = Mock(), self.root / f"{uuid.uuid4().hex}{suffix}"
            service.submit(queue, operation, list(files), target, options, private)
            service.job_kind().handler(self.context(**queue.submit.call_args.args[1]))
            return target

        marked = run("watermark", source, private={"text": "गोपनीय"})
        self.assertEqual(len(PdfReader(marked).pages[0].images), 1)
        locked = run("protect", source, private={"password": "strong enough"})
        self.assertTrue(PdfReader(locked).is_encrypted)
        self.assertFalse(PdfReader(run("unprotect", locked, private={"password": "strong enough"})).is_encrypted)
        self.assertIn("/Annots", PdfReader(run("note", source, private={"text": "जाँच"}, page=1)).pages[0])
        self.assertTrue(run("number", source, marked, suffix=".zip").read_bytes().startswith(b"PK"))
        self.assertTrue(run("to_images", source, suffix=".zip").read_bytes().startswith(b"PK"))
        self.assertTrue(service.printable(source).startswith(b"%PDF-"))
        self.assertEqual([item.name for item in self.root.iterdir() if item.is_dir()], [])

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires bundled translation models")
    def test_bundled_translation(self):
        from unittest.mock import Mock

        from engine.translate_service import TranslateService

        service = TranslateService(self.root, Path(sys._MEIPASS) / "translation-models")
        samples = [("en-hi", "This is a book.", "[अ-ह]"), ("hi-en", "यह एक किताब है।", "[A-Za-z]")]
        for direction, text, expected in samples:
            with self.subTest(direction=direction):
                self.assertIn(direction, service.directions())
                queue = Mock()
                service.submit(queue, direction, text)
                ctx = self.context(**queue.submit.call_args.args[1])
                service.job_kind().handler(ctx)
                self.assertRegex(service.result(ctx.job_id)["text"], expected)

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires bundled translation models")
    def test_paragraphs_and_documents(self):
        """Several paragraphs of text, then a DOCX and a TXT, with the packaged worker and the real models."""
        from unittest.mock import Mock

        from docx import Document

        from engine.translate_service import TranslateService

        service = TranslateService(self.root, Path(sys._MEIPASS) / "translation-models")

        def run(direction, content):
            queue = Mock()
            service.submit(queue, direction, content)
            params = queue.submit.call_args.args[1]
            self.assertNotIn(str(content), str(params))
            ctx = self.context(**params)
            service.job_kind().handler(ctx)
            return service.result(ctx.job_id)

        text = "The office is closed today. Please come on 26 January.\n\nSend the file to the director."
        made = run("en-hi", text)["text"].split("\n")
        self.assertEqual(len(made), 3)
        self.assertEqual(made[1], "")
        self.assertRegex(made[0], "[अ-ह].*26.*")
        self.assertRegex(made[2], "[अ-ह]")
        back = run("hi-en", "कार्यालय आज बंद है। कल आइए।\n\nयह एक किताब है।")["text"].split("\n")
        self.assertEqual([bool(line) for line in back], [True, False, True])
        self.assertRegex(back[2], "[Bb]ook")

        source = self.root / "picked.docx"
        document = Document()
        document.add_heading("Holiday notice", 1)
        document.add_paragraph("The office will be closed on 26 January.")
        document.add_paragraph("")
        document.add_paragraph("Bring your card.", style="List Bullet")
        document.save(source)
        before = source.read_bytes()
        result = run("en-hi", source)
        self.assertEqual(result["formats"], ["h1||", "||", "||", "bullet||"])
        self.assertEqual(result["source"].split("\n")[0], "Holiday notice")
        lines = result["text"].split("\n")
        self.assertEqual([bool(line) for line in lines], [True, True, False, True])
        self.assertTrue(all(max(line) >= "ऀ" for line in lines if line))
        self.assertFalse(result["numbers_differ"])
        self.assertEqual(source.read_bytes(), before)
        plain = self.root / "picked.txt"
        plain.write_text("This is a book.\n\nThis is a school.", encoding="utf-8")
        self.assertEqual(len(run("en-hi", plain)["text"].split("\n")), 3)
        broken = self.root / "broken.docx"
        broken.write_bytes(b"not a document")
        with self.assertRaisesRegex(JobFailed, "unreadable_document"):
            run("en-hi", broken)

    @unittest.skipUnless(os.environ.get("IOAI_TEST_BUNDLE"), "requires the bundled engine")
    def test_translation_pdf(self):
        from engine import translate_views
        from engine.translate_service import TranslateService

        service = TranslateService(self.root, self.root)
        job = "b" * 32
        service._results[job] = {"text": "अवकाश सूचना\nCard number 42", "numbers_differ": False,
                                 "source": "x\ny", "formats": ["h1|center|", "bullet||"]}
        translate_views.set_translate_service(service)
        self.addCleanup(translate_views.set_translate_service, None)
        target = self.root / "out.pdf"
        translate_views._write({"format": "pdf", "text": service.result(job)["text"], "job_id": job}, target)
        if os.environ.get("IOAI_KEEP"):
            Path(os.environ["IOAI_KEEP"]).write_bytes(target.read_bytes())
        pages = PdfReader(target).pages
        self.assertEqual(len(pages), 1)
        text = pages[0].extract_text()
        self.assertIn("Card number 42", text)
        self.assertRegex(text, "[अ-ह]")

    def test_translation_rejects_substituted_pack(self):
        import time

        from engine.translate import MODELS
        from engine.translate_service import _WORKER

        files = [self.root / name for name in MODELS["en-hi"]]
        for path in files:
            path.write_bytes(b"synthetic-invalid")
        self.assertTrue(self.boundary.verified(no_children=True))
        with self.assertRaisesRegex(JobFailed, "translation_unavailable"):
            self.boundary.run(
                _WORKER, uuid.uuid4().hex, {"direction": "en-hi", "text": "test", "staging": str(self.root)},
                threading.Event(), time.monotonic() + 30, lambda _: None, inputs={}, outputs=("result.json",),
                no_children=True, folders={"models": (files, 1024)},
            )
        self.assertFalse((self.root / "result.json").exists())
