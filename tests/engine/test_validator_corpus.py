"""Validator compatibility and fuzzing (task 9): false refusals and security failures are MEASURED, not assumed.

Corpus: documents made by python-docx, openpyxl, python-pptx and by the real LibreOffice (ODF and OOXML), with tables,
images, formulas, charts, hyperlinks and Hindi text. No Microsoft Office is available, so no genuine Office-made file
is in it: that is a stated limit. A refusal of a legitimate document is a FALSE REFUSAL; the known ones are listed in
KNOWN_FALSE_REFUSALS with their reason, and any new one fails the test. Fuzzing is seeded and bounded.
"""

import io
import json
import os
import random
import re
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pytest
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as SheetImage
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
from test_engine_real import ENGINE, HINDI, fixture
from test_validator_macros import PERMISSIVE, macro_files  # noqa: F401 - a fixture

from core.private_dirs import ensure_private_directory
from engine.validator import validate_file, validate_stream

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0"
    "00000301010018dd8db00000000049454e44ae426082"
)
EVIDENCE: dict[str, Any] = {}
WITH_ENGINE = ENGINE.state == "available" or bool(os.environ.get("IOAI_TEST_BUNDLE"))

# Legitimate documents the validator refuses TODAY, and why. Fail-closed by design; each needs a reviewed allow-list
# before it can be accepted (embedded workbooks and sub-documents are parsed by LibreOffice's own readers).
KNOWN_FALSE_REFUSALS = {
    "pptx-chart (python-pptx, embedded workbook)": {"embedded_object", "external_data", "unsupported_part"},
    "ods formulas, chart, Hindi (LibreOffice)": {"embedded_object", "external_reference", "unsupported_part"},
}


@pytest.fixture(scope="module", autouse=True)
def save_evidence(tmp_path_factory: pytest.TempPathFactory) -> Any:
    yield
    folder = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or tmp_path_factory.mktemp("evidence"))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "validator-corpus.json").write_text(json.dumps(EVIDENCE, indent=1, ensure_ascii=False), encoding="utf-8")


def library_corpus(folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    picture = folder / "pixel.png"
    picture.write_bytes(PNG)
    made: dict[str, Path] = {}

    document = docx.Document()
    document.add_heading("Heading", 1)
    document.add_paragraph(HINDI)
    document.add_paragraph("item", style="List Bullet")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "A1 " + HINDI
    document.save(str(folder / "text-table.docx"))
    made["docx text, heading, list, table, Hindi"] = folder / "text-table.docx"
    document = docx.Document()
    document.add_picture(str(picture))
    document.sections[0].header.paragraphs[0].text = "header"
    document.sections[0].footer.paragraphs[0].text = "footer"
    document.save(str(folder / "image-header.docx"))
    made["docx image, header, footer"] = folder / "image-header.docx"
    document = docx.Document()
    paragraph = document.add_paragraph("see ")
    relationship = document.part.relate_to(
        "https://example.org/", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    assert relationship
    document.save(str(folder / "link.docx"))
    made["docx external hyperlink (https)"] = folder / "link.docx"
    assert paragraph

    book = openpyxl.Workbook()
    sheet = book.worksheets[0]
    for row in range(1, 6):
        sheet.cell(row, 1, row)
        sheet.cell(row, 2, f"=A{row}*2")
    sheet["C1"], sheet["D1"] = HINDI, "=SUM(B1:B5)"
    sheet.merge_cells("E1:F1")
    validation = DataValidation(type="list", formula1='"a,b,c"')
    sheet.add_data_validation(validation)
    validation.add("G1")
    book.save(folder / "formulas.xlsx")
    made["xlsx formulas, merge, data validation, Hindi"] = folder / "formulas.xlsx"
    book = openpyxl.Workbook()
    sheet = book.worksheets[0]
    for row in range(1, 6):
        sheet.cell(row, 1, row)
        sheet.cell(row, 2, row * 3)
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=5))
    sheet.add_chart(chart, "D2")
    book.save(folder / "chart.xlsx")
    made["xlsx chart (openpyxl)"] = folder / "chart.xlsx"
    book = openpyxl.Workbook()
    book.worksheets[0].add_image(SheetImage(str(picture)), "B2")
    book.save(folder / "image.xlsx")
    made["xlsx image"] = folder / "image.xlsx"

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = HINDI  # type: ignore[union-attr]
    slide.notes_slide.notes_text_frame.text = "notes"  # type: ignore[union-attr]
    deck.save(str(folder / "title-notes.pptx"))
    made["pptx title, notes, Hindi"] = folder / "title-notes.pptx"
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_picture(str(picture), Inches(1), Inches(1))
    slide.shapes.add_table(2, 2, Inches(2), Inches(2), Inches(3), Inches(1))
    deck.save(str(folder / "picture-table.pptx"))
    made["pptx picture, table"] = folder / "picture-table.pptx"
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    data = CategoryChartData()
    data.categories = ["a", "b"]
    data.add_series("s", (1, 2))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(4), Inches(3), data)
    deck.save(str(folder / "chart.pptx"))
    made["pptx-chart (python-pptx, embedded workbook)"] = folder / "chart.pptx"
    return made


def mac_corpus(folder: Path) -> dict[str, Path]:
    """Documents typed and saved by the engine inside a packaged Mac application."""
    from engine import mac_documents, mac_live
    from engine.mac_bundle import bundle_paths

    ensure_private_directory(folder)
    usual, made = mac_documents.paths, {}
    mac_documents.paths = lambda: bundle_paths(Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True))
    picture = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(picture, "PNG")
    steps = {"writer": ("table", "footnote"), "sheets": ("chart",), "slides": ("rectangle",)}
    try:
        for kind, text in (("writer", HINDI), ("sheets", f"{HINDI}\t2\nb\t3"), ("slides", f"{HINDI}\nbody")):
            session = mac_live.Session(kind, text, 0, "plain")
            try:
                session.send("view")
                if kind == "sheets":
                    session.send("goto", "A1:B2")
                for op in steps[kind]:
                    session.send(op, "", [2, 2, 0, 0] if op == "table" else [0, 0, 0, 0])
                if kind != "writer":
                    session.send("image", image=picture.getvalue())
                path = folder / ("engine" + mac_documents.EXT[kind])
                path.write_bytes(mac_live._export(session))
                made[f"{path.suffix[1:]} made by the engine of the Mac application, Hindi"] = path
            finally:
                session.close()
        for kind, name in (("writer", "invoice"), ("sheets", "monthly-budget"), ("slides", "business-presentation")):
            session = mac_live.Session(kind, "", 0, "plain", None, name)
            try:
                session.send("view")
                path = folder / (name + mac_documents.EXT[kind])
                path.write_bytes(mac_live._export(session))
                made[f"{path.suffix[1:]} template {name} saved by the engine of the Mac application"] = path
            finally:
                session.close()
    finally:
        mac_documents.paths = usual
    return made


@pytest.fixture(scope="module")
def corpus(tmp_path_factory: pytest.TempPathFactory, macro_files: Path) -> dict[str, Path]:  # noqa: F811
    root = tmp_path_factory.mktemp("corpus")
    made = library_corpus(root / "lib")
    if sys.platform == "darwin" and os.environ.get("IOAI_TEST_BUNDLE"):
        made.update(mac_corpus(root / "mac"))
    if ENGINE.state == "available":
        work = ensure_private_directory(root / "lo")
        picture = work / "pixel.png"
        picture.write_bytes(PNG)
        built = fixture(work, "make_corpus", PERMISSIVE, folder=str(work), picture=str(picture), text=HINDI)
        EVIDENCE["libreoffice_builder_report"] = built
        for name, label in (
            ("corpus.odt", "odt table, image, Hindi (LibreOffice)"), ("corpus-lo.docx", "docx table, image, Hindi (LibreOffice)"),  # noqa: E501 - test data
            ("corpus.ods", "ods formulas, chart, Hindi (LibreOffice)"), ("corpus-lo.xlsx", "xlsx formulas, chart, Hindi (LibreOffice)"),  # noqa: E501 - test data
            ("corpus.odp", "odp shapes, image, Hindi (LibreOffice)"), ("corpus-lo.pptx", "pptx shapes, image, Hindi (LibreOffice)"),  # noqa: E501 - test data
        ):
            if (work / name).exists():
                made[label] = work / name
        for suffix in ("xlsm", "docm", "pptm"):
            made[f"{suffix} macro-enabled container (LibreOffice)"] = macro_files / f"macro.{suffix}"
        for suffix in ("ods", "odt", "odp"):
            made[f"{suffix} with a Basic module (LibreOffice)"] = macro_files / f"macro.{suffix}"
    return made


def test_false_refusals_are_measured_and_only_the_known_ones_exist(corpus: dict[str, Path]) -> None:
    """TEST-VAL-60: acceptance of legitimate documents, recorded per file. A new false refusal fails the test."""
    rows = {}
    for label, path in corpus.items():
        result = validate_file(path, allow_macros=True)
        rows[label] = {
            "format": path.suffix, "accepted": result.accepted,
            "refused_for": sorted({finding.code for finding in result.findings}),
        }
    refused = {label: row for label, row in rows.items() if not row["accepted"]}
    EVIDENCE["corpus"] = rows
    EVIDENCE["summary"] = {
        "documents": len(rows), "accepted": len(rows) - len(refused), "refused": len(refused),
        "false_refusal_rate": round(len(refused) / len(rows), 3),
        "genuine_microsoft_office_files": 0,
    }
    unexpected = {label: row["refused_for"] for label, row in refused.items() if label not in KNOWN_FALSE_REFUSALS}
    assert unexpected == {}, f"new false refusals: {unexpected}"
    for label, codes in KNOWN_FALSE_REFUSALS.items():
        if label in refused:
            assert set(refused[label]["refused_for"]) == codes, label
    # Without an engine only the documents made by the three libraries exist.
    assert len(rows) >= (14 if WITH_ENGINE else 9)


def test_a_legitimate_corpus_document_is_refused_by_default_only_when_it_carries_macros(
    corpus: dict[str, Path],
) -> None:
    """TEST-VAL-61: without allow_macros, exactly the macro-bearing documents are refused (and only for 'macro')."""
    for label, path in corpus.items():
        result = validate_file(path)
        carries = "macro" in label.lower() or "Basic module" in label
        if label in KNOWN_FALSE_REFUSALS:
            continue
        assert result.accepted != carries, (label, [f.code for f in result.findings])


# --- fuzzing -------------------------------------------------------------------------------------------------------

def mutate_bytes(data: bytes, rng: random.Random) -> bytes:
    kind = rng.choice(["flip", "truncate", "delete", "swap", "insert", "zero"])
    raw = bytearray(data)
    if kind == "flip":
        for _ in range(rng.randint(1, 8)):
            raw[rng.randrange(len(raw))] ^= 1 << rng.randrange(8)
    elif kind == "truncate":
        raw = raw[: rng.randrange(1, len(raw))]
    elif kind == "delete":
        start = rng.randrange(len(raw))
        del raw[start:start + rng.randint(1, 200)]
    elif kind == "swap":
        a, b = sorted(rng.sample(range(len(raw)), 2))
        raw[a:a + 50], raw[b:b + 50] = raw[b:b + 50], raw[a:a + 50]
    elif kind == "insert":
        position = rng.randrange(len(raw))
        raw[position:position] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 64)))
    else:
        start = rng.randrange(len(raw))
        raw[start:start + rng.randint(1, 64)] = bytes(rng.randint(1, 64))
    return bytes(raw)


def test_random_byte_mutations_never_crash_hang_or_get_accepted_by_mistake(
    corpus: dict[str, Path], tmp_path: Path
) -> None:
    """TEST-VAL-62: seeded byte-level fuzzing. The validator must return a result, quickly, and never raise.

    A mutated file that is still accepted is allowed (many mutations land in compressed data that is checked by CRC,
    or in harmless bytes); what is counted is exceptions and slow answers.
    """
    rng = random.Random(20261202)  # noqa: S311 - reproducible test data
    seeds = [path for label, path in corpus.items() if label not in KNOWN_FALSE_REFUSALS][:12]
    stats = {"runs": 0, "accepted": 0, "refused": 0, "exceptions": 0, "slowest_seconds": 0.0}
    for path in seeds:
        original = path.read_bytes()
        for _ in range(60):
            mutated = tmp_path / ("m" + path.suffix)
            mutated.write_bytes(mutate_bytes(original, rng))
            started = time.perf_counter()
            try:
                with mutated.open("rb") as handle:
                    result = validate_stream(handle, path.suffix, allow_macros=True)
            except Exception:  # noqa: BLE001 - counted and failed below
                stats["exceptions"] += 1
                continue
            stats["slowest_seconds"] = max(stats["slowest_seconds"], round(time.perf_counter() - started, 3))
            stats["runs"] += 1
            stats["accepted" if result.accepted else "refused"] += 1
    EVIDENCE["byte_fuzz"] = stats
    assert stats["exceptions"] == 0 and stats["slowest_seconds"] < 5 and stats["runs"] == 60 * len(seeds)
    assert stats["runs"] >= (600 if WITH_ENGINE else 480)


OOXML_PAYLOADS = {
    "altChunk": '<w:altChunk xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>',
    "oleObj": '<p:oleObj xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
    "externalData": '<c:externalData xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"/>',
    "field": '<w:instrText xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">INCLUDEPICTURE</w:instrText>',  # noqa: E501 - test data
    "webservice": "<f>WEBSERVICE(&quot;http://x/y&quot;)</f>",
    "url attribute": '<a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" src="http://canary.example/x"/>',  # noqa: E501 - test data
    "script url": '<x:i xmlns:x="urn:x" y="vnd.sun.star.script:Standard.M.Main?language=Basic"/>',
}
ODF_PAYLOADS = {
    "plugin": '<draw:plugin xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="http://x/y.mp4"/>',  # noqa: E501 - test data
    "external image": '<draw:image xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="http://x/y.png"/>',  # noqa: E501 - test data
    "dde": '<table:dde-source xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"/>',
    "section source": '<text:section-source xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"/>',
    "object": '<draw:object xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"/>',
    "formula": '<table:table-cell xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" table:formula="of:=WEBSERVICE(&quot;http://x&quot;)"/>',  # noqa: E501 - test data
}


def inject(source: Path, target: Path, payload: str, rng: random.Random) -> Path | None:
    """Rewrites the package with `payload` inserted inside a randomly chosen XML part (a valid zip is kept)."""
    with zipfile.ZipFile(source) as archive:
        names = [n for n in archive.namelist() if n.endswith(".xml") and not n.endswith((".rels", "[Content_Types].xml", "manifest.xml"))]  # noqa: E501 - test data
        if not names:
            return None
        chosen = rng.choice(names)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
            for info in archive.infolist():
                data = archive.read(info.filename)
                if info.filename == chosen:
                    text = data.decode("utf-8", "replace")
                    closers = [m.start() for m in re.finditer(r"</[A-Za-z]", text)]
                    if not closers:
                        return None
                    at = rng.choice(closers)
                    data = (text[:at] + payload + text[at:]).encode("utf-8")
                out.writestr(info, data, compress_type=info.compress_type)
    return target


def test_injected_hostile_content_is_always_refused(corpus: dict[str, Path], tmp_path: Path) -> None:
    """TEST-VAL-63: SECURITY FAILURES measured. A hostile element inserted at a random place of a random XML part of a
    legitimate document must be refused. Any acceptance is a security failure and fails the test."""
    rng = random.Random(20261203)  # noqa: S311 - reproducible test data
    failures: list[str] = []
    runs = 0
    for label, path in corpus.items():
        if label in KNOWN_FALSE_REFUSALS or "macro" in label.lower() or "Basic module" in label:
            continue
        payloads = ODF_PAYLOADS if path.suffix in (".odt", ".ods", ".odp") else OOXML_PAYLOADS
        for name, payload in payloads.items():
            for _ in range(4):
                target = tmp_path / ("i" + path.suffix)
                if inject(path, target, payload, rng) is None:
                    continue
                runs += 1
                result = validate_file(target, allow_macros=True)
                if result.accepted:
                    failures.append(f"{label}: {name}")
    EVIDENCE["injection_fuzz"] = {"runs": runs, "accepted_by_mistake": len(failures), "cases": sorted(set(failures))[:20]}  # noqa: E501 - test data
    assert runs >= (300 if WITH_ENGINE else 200)
    assert failures == [], f"hostile content accepted: {sorted(set(failures))[:10]}"
