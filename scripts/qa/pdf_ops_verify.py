"""Reads what scripts/qa/installed_pdf_ops_check.ps1 produced, with libraries other than the ones that wrote it.
Usage: python pdf_ops_verify.py <work folder>. Prints PASS/FAIL lines; exit 1 on any FAIL."""

import io
import sys
import zipfile
from pathlib import Path

import pypdf
import pypdfium2
from PIL import Image, ImageChops, ImageStat

failures = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    failures += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, detail)


def page_texts(source: bytes | Path) -> list[str]:
    document = pypdfium2.PdfDocument(source)
    try:
        return [page.get_textpage().get_text_range() for page in document]
    finally:
        document.close()


def main(work: Path) -> None:
    out = work / "out-ops"
    original = work / "one.pdf"

    rotated = pypdf.PdfReader(str(out / "rotated.pdf"))
    angles = [page.rotation % 360 for page in rotated.pages]
    check("rotate_only_page_two_by_90", len(angles) == 3 and angles == [0, 90, 0], str(angles))
    kept = page_texts(out / "rotated.pdf")
    check("rotate_text_kept", all(f"Invoice page {n} synthetic" in t for n, t in enumerate(kept, 1)))

    texts = page_texts(out / "reordered.pdf")
    in_order = len(texts) == 2 and "page 3" in texts[0] and "page 1" in texts[1]
    check("reorder_pages_3_then_1", in_order, str([t[:24] for t in texts]))

    with zipfile.ZipFile(out / "parts.zip") as archive:
        names = sorted(archive.namelist())
        parts = [archive.read(name) for name in names]
    counts = [len(pypdf.PdfReader(io.BytesIO(part)).pages) for part in parts]
    check("split_gives_three_one_page_parts", counts == [1, 1, 1], f"{names} {counts}")
    ordered = [page_texts(part)[0] for part in parts]
    check("split_parts_in_page_order", all(f"Invoice page {n} synthetic" in t for n, t in enumerate(ordered, 1)))

    with zipfile.ZipFile(out / "pictures.zip") as archive:
        sizes = [Image.open(io.BytesIO(archive.read(name))).size for name in sorted(archive.namelist())]
    check("pictures_extracted_two_900x700", sizes == [(900, 700), (900, 700)], str(sizes))

    made = pypdf.PdfReader(str(out / "from-pictures.pdf"))
    image_sizes = [page.images[0].image.size for page in made.pages]
    two_pages = image_sizes == [(1400, 220), (1400, 220)] and len(made.pages) == 2
    check("pictures_to_pdf_two_pages_in_order", two_pages, str(image_sizes))
    scan = Image.open(work / "scan.png").convert("RGB")
    first = made.pages[0].images[0].image.convert("RGB")
    # The program stores pictures as JPEG, so the page is close to the picture, not identical to it.
    difference = ImageChops.difference(first, scan)
    mean = sum(ImageStat.Stat(difference).mean) / 3
    same = first.size == scan.size and mean < 2
    detail = f"mean difference {mean:.3f} of 255 (JPEG)"
    check("pictures_to_pdf_first_page_is_scan_png", same, detail)

    compressed = out / "compressed.pdf"
    before = (work / "pictures.pdf").stat().st_size
    after = compressed.stat().st_size
    reader = pypdf.PdfReader(str(compressed))
    readable = len(reader.pages) == 2 and all(page.images[0].image.size for page in reader.pages)
    check("compress_is_smaller_and_readable", after < before and readable, f"{before} -> {after} bytes")
    check("original_one_pdf_still_three_pages", len(pypdf.PdfReader(str(original)).pages) == 3)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(Path(sys.argv[1]))
    sys.exit(1 if failures else 0)
