"""Synthetic inputs for scripts/qa/installed_modules_check.ps1 (PDF Studio, Document OCR, Secure Locker, Translator).
Developer tool, never packaged. Usage: python modules_fixtures.py <folder>"""

import random
import sys
from pathlib import Path

import pypdf
from docx import Document
from PIL import Image, ImageDraw, ImageFont
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

ARIAL = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 44)
NIRMALA = ImageFont.truetype(r"C:\Windows\Fonts\Nirmala.ttc", 48)
HINDI = "यह हिन्दी पाठ निकालने की जाँच है।"


def text_pdf(path: Path, pages: int, word: str) -> None:
    writer = pypdf.PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for number in range(1, pages + 1):
        page = writer.add_blank_page(width=400 + number, height=300)
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 20 Tf 30 150 Td ({word} page {number} synthetic) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
        fonts = DictionaryObject({NameObject("/F1"): font})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    with path.open("wb") as handle:
        writer.write(handle)


def line_image(text: str, font: ImageFont.FreeTypeFont, size: tuple[int, int] = (1400, 220)) -> Image.Image:
    image = Image.new("L", size, 255)
    ImageDraw.Draw(image).text((60, 70), text, font=font, fill=0)
    return image


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    text_pdf(folder / "one.pdf", 3, "Invoice")
    text_pdf(folder / "two.pdf", 2, "Ledger")
    line_image("Installed check 4821", ARIAL).save(folder / "scan.png")
    line_image(HINDI, NIRMALA).save(folder / "hindi.png")
    pages = [line_image(f"This is the {name} page", ARIAL) for name in ("alpha", "bravo", "charlie")]
    pages[0].save(folder / "scan3.pdf", "PDF", save_all=True, append_images=pages[1:], resolution=150)
    noise = random.Random(11)  # noqa: S311 - a fixed synthetic picture
    # Two pages that are mostly picture, so that Compress has something to reduce.
    big = [Image.frombytes("RGB", (900, 700), noise.randbytes(900 * 700 * 3)) for _ in range(2)]  # noqa: S311
    big[0].save(folder / "pictures.pdf", "PDF", save_all=True, append_images=big[1:], resolution=100)
    document = Document()
    document.add_paragraph("Synthetic locker content 7319 — उदाहरण")
    document.save(folder / "vault-sample.docx")
    (folder / "vault-big.txt").write_bytes(random.Random(7).randbytes(300_000).hex().encode())  # noqa: S311 - a fixed synthetic file


if __name__ == "__main__":
    main(Path(sys.argv[1]))
