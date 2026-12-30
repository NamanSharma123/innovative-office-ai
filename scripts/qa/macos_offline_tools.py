"""Synthetic Cocoa acceptance for the bundled OCR, translation and single-file locker."""
import secrets
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

JS = """
const body=txt=>document.body.innerText.includes(txt);
const put=(el,v)=>{
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,v);
    el.dispatchEvent(new Event('input',{bubbles:true}));
};
const passwords=()=>[...document.querySelectorAll('section[aria-label="Lock one file"] input[type=password]')];
const output=()=>document.querySelectorAll('main textarea')[1]?.value || '';
"""
STEPS = [
    ("pdf", "location.hash='#/pdf'", """q('input[value="rotate"]')"""),
    ("rotate", """q('input[value="rotate"]').click()""", "b('Choose a PDF file')"),
    ("pdf-preview", "b('Choose a PDF file').click()", "b('Next page') && !b('Rotate').disabled"),
    ("next-page", "b('Next page').click()", "body('Page 2 of 2')"),
    ("pdf-output", "b('Rotate').click()", "b('View the result here')"),
    ("pdf-result", "b('View the result here').click()", "body('turned.pdf')"),

    ("ocr-open", "location.hash='#/ocr'", "b('Choose a picture')"),
    ("ocr-pick", "b('Choose a picture').click()", "b('Read text')"),
    ("ocr-read", "b('Read text').click()", "q('main textarea')?.value.includes('OFFICE TEST 123')"),
    ("ocr-edit", "put(q('main textarea'),'Edited')", "b('Restore recognised text')"),
    ("ocr-restore", "b('Restore recognised text').click()", "q('main textarea').value.includes('OFFICE TEST 123')"),
    ("ocr-word", "b('Save as Word').click()", "body('Saved scan.docx')"),
    ("ocr-sheet", "b('Save as Excel').click()", "body('Saved scan.xlsx')"),
    ("ocr-text", "b('Save as text file').click()", "body('Saved scan.txt')"),
    ("translator-open", "location.hash='#/translator'", "b('Translate')"),
    ("english", "put(q('main textarea'),'This is a book.')", "!b('Translate').disabled"),
    ("hindi", "b('Translate').click()", "/[अ-ह]/.test(output())"),
    ("edit-translation", "put(document.querySelectorAll('main textarea')[1],'Edited')", "b('Restore translation')"),
    ("restore-translation", "b('Restore translation').click()", "/[अ-ह]/.test(output())"),
    ("translation-word", "b('Save as Word').click()", "body('Saved translation.docx')"),
    ("translation-text", "b('Save as text').click()", "body('Saved translation.txt')"),
    ("swap", "b('Swap languages').click()", "q('main textarea').lang==='hi'"),
    ("source", "put(q('main textarea'),'यह एक किताब है।')", "!b('Translate').disabled"),
    ("translated", "b('Translate').click()", "/book/i.test(output())"),
    ("locker-open", "location.hash='#/locker'", "b('Choose a file to lock')"),
    ("locker-pick", "b('Choose a file to lock').click()", "body('scan.txt')"),
    ("match", "passwords().forEach(el=>put(el,secret))", "!b('Save locked copy').disabled"),
    ("locked", "b('Save locked copy').click()", "body('Saved test.ioailock') && passwords().every(el=>!el.value)"),
    ("unlock", "document.querySelectorAll('input[name=locker]')[1].click()", "b('Choose a locked file')"),
    ("locked-pick", "b('Choose a locked file').click()", "body('test.ioailock')"),
    ("incorrect", "put(passwords()[0],secret+'x')", "!b('Save unlocked copy').disabled"),
    ("refused", "b('Save unlocked copy').click()", "body('password is wrong') && !passwords()[0].value"),
    ("correct", "put(passwords()[0],secret)", "!b('Save unlocked copy').disabled"),
    ("unlocked", "b('Save unlocked copy').click()", "body('Saved restored.txt') && !passwords()[0].value"),
]


def prepare(root: Path) -> str:
    from pypdf import PdfWriter

    pdf = PdfWriter()
    for width in (240, 300):
        pdf.add_blank_page(width=width, height=400)
    pdf.write(root / "source.pdf")
    (root / "original").write_bytes((root / "source.pdf").read_bytes())
    image = Image.new("RGB", (1100, 220), "white")
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 78)
    ImageDraw.Draw(image).text((60, 45), "OFFICE TEST 123", font=font, fill="black")
    image.save(root / "scan.png")
    return JS + "const secret='" + secrets.token_hex(16) + "';"


def pickers(root: Path) -> None:
    from core import document_views

    files = iter(["scan.txt", "test.ioailock"])
    outputs = iter(["turned", "scan", "scan", "scan", "translation", "translation", "test", "restored", "restored"])
    document_views.set_file_picker(lambda: str(root / "source.pdf"))
    document_views.set_image_picker(lambda: str(root / "scan.png"))
    document_views.set_any_picker(lambda: str(root / next(files)))
    document_views.set_save_picker(lambda ext: str(root / (next(outputs) + ext)))


def verify(root: Path) -> None:
    from pypdf import PdfReader

    if (root / "original").read_bytes() != (root / "source.pdf").read_bytes():
        raise AssertionError("PDF source changed")
    if [page.rotation for page in PdfReader(root / "turned.pdf").pages] != [90, 90]:
        raise AssertionError("PDF rotation mismatch")
    print("PASS rotated PDF and unchanged source", flush=True)
    for stem in ("scan", "translation"):
        text = (root / f"{stem}.txt").read_text(encoding="utf-8-sig").strip()
        if not text or (stem == "scan" and text != "OFFICE TEST 123"):
            raise AssertionError("Unexpected text export")
        with zipfile.ZipFile(root / f"{stem}.docx") as doc:
            if text not in doc.read("word/document.xml").decode():
                raise AssertionError("Word export mismatch")
    with zipfile.ZipFile(root / "scan.xlsx") as workbook:
        if b"OFFICE TEST 123" not in workbook.read("xl/worksheets/sheet1.xml"):
            raise AssertionError("Excel export mismatch")
    if (root / "restored.txt").read_bytes() != (root / "scan.txt").read_bytes():
        raise AssertionError("Locker output mismatch")
    print("PASS five export contents and Locker byte comparison", flush=True)
