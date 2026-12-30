"""Run real packaged workers, using synthetic files only, on an Apple Silicon build host."""

import os
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter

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
