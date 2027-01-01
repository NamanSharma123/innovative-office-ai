"""Things added to a PDF inside the limited worker: watermark, page numbers, notes, highlights, passwords.

Called only from engine.pdf, so every input has already passed that module's size and page limits.
"""

import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jobs.registry import JobFailed

MAX_MARK_TEXT = 100
MAX_NOTE_TEXT = 2_000
MAX_HIGHLIGHTS = 2_000
MIN_PASSWORD, MAX_PASSWORD_BYTES = 8, 127   # AES-256 PDF passwords hold at most 127 bytes of UTF-8
_STAMP_SIDE = 1_600


def _writer(reader: Any) -> Any:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.append(reader)
    return writer


def _overlay(width: float, height: float, content: bytes, resources: Any) -> Any:
    """One page holding only `content`, for `merge_page` to place over a real page."""
    from pypdf import PageObject
    from pypdf.generic import NameObject, StreamObject

    page = PageObject.create_blank_page(width=width, height=height)
    stream = StreamObject()
    stream.set_data(content)
    page[NameObject("/Contents")] = stream
    page[NameObject("/Resources")] = resources
    return page


def _place(page: Any, make: Callable[[float, float], Any]) -> None:
    """Puts an overlay on the visible part of a page, upright however the page is turned."""
    from pypdf import Transformation

    if page.rotation:
        page.transfer_rotation_to_content()
    box = page.cropbox
    overlay = make(float(box.width), float(box.height))
    page.merge_transformed_page(overlay, Transformation().translate(float(box.left), float(box.bottom)))


def latin_stamp(text: str) -> Any:
    """Grey letters on nothing, for text Pillow's own font can draw. Scripts that need shaping are drawn by the
    application before the worker starts (engine.pdf_stamp)."""
    from PIL import Image, ImageDraw, ImageFont

    if any(ord(letter) > 0xFF for letter in text):
        raise JobFailed("text_unsupported")
    font = ImageFont.load_default(size=160)
    left, top, right, bottom = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=font)
    alpha = Image.new("L", (max(1, int(right - left)) + 20, max(1, int(bottom - top)) + 20), 0)
    ImageDraw.Draw(alpha).text((10 - left, 10 - top), text, font=font, fill=255)
    return alpha


def _stamp_image(alpha: Any) -> Any:
    """The letters as a transparent picture object."""
    from pypdf.generic import DecodedStreamObject, NameObject, NumberObject

    alpha.thumbnail((_STAMP_SIDE, _STAMP_SIDE))

    def picture(data: bytes) -> Any:
        plain = DecodedStreamObject()
        plain.set_data(data)
        stream = plain.flate_encode()
        for key, value in (("/Type", NameObject("/XObject")), ("/Subtype", NameObject("/Image")),
                           ("/Width", NumberObject(alpha.width)), ("/Height", NumberObject(alpha.height)),
                           ("/ColorSpace", NameObject("/DeviceGray")), ("/BitsPerComponent", NumberObject(8))):
            stream[NameObject(key)] = value
        return stream

    mask = picture(alpha.point(lambda value: value * 30 // 100).tobytes())
    image = picture(bytes([90]) * (alpha.width * alpha.height))
    return image, mask


def watermark(reader: Any, text: str, stamp: Path | None, target: Path, report: Callable[[int], None]) -> int:
    from PIL import Image
    from pypdf.generic import DictionaryObject, NameObject

    if stamp is None:
        alpha = latin_stamp(text)
    else:
        with Image.open(stamp, formats=("PNG",)) as opened:
            alpha = opened.convert("L")
    writer = _writer(reader)
    image, mask = _stamp_image(alpha)
    # One shared picture, however many pages there are.
    image[NameObject("/SMask")] = writer._add_object(mask)
    resources = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Mark"): writer._add_object(image)}),
    })

    def make(width: float, height: float) -> Any:
        # Across the page at 45 degrees, as wide as fits.
        length = 0.75 * min(width, height) * 1.2
        tall = length * alpha.height / alpha.width
        half = 0.70710678
        x = width / 2 - half * (length - tall) / 2
        y = height / 2 - half * (length + tall) / 2
        turn = f"q {half:.6f} {half:.6f} {-half:.6f} {half:.6f} {x:.3f} {y:.3f} cm "
        return _overlay(width, height, (turn + f"{length:.3f} 0 0 {tall:.3f} 0 0 cm /Mark Do Q").encode(), resources)

    count = len(writer.pages)
    for index, page in enumerate(writer.pages, start=1):
        _place(page, make)
        report(10 + 80 * index // count)
    _save(writer, target)
    return count


def number(reader: Any, start: int, target: Path, report: Callable[[int], None]) -> int:
    from pypdf.generic import DictionaryObject, NameObject

    writer = _writer(reader)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/Num"): font})})
    count = len(writer.pages)
    for index, page in enumerate(writer.pages):
        label = str(start + index)

        def make(width: float, height: float, label: str = label) -> Any:
            # Every Helvetica digit is 0.556 of the size wide.
            x = width / 2 - len(label) * 0.556 * 10 / 2
            return _overlay(width, height, f"BT /Num 10 Tf 0 g {x:.3f} 24 Td ({label}) Tj ET".encode(), resources)

        _place(page, make)
        report(10 + 80 * (index + 1) // count)
    _save(writer, target)
    return count


def note(reader: Any, page_number: int, text: str, target: Path) -> int:
    """A sticky note in the top corner of one page."""
    from pypdf.annotations import Text

    writer = _writer(reader)
    count = len(writer.pages)
    if not 1 <= page_number <= count:
        raise JobFailed("invalid_pages")
    if not text.strip() or len(text) > MAX_NOTE_TEXT:
        raise JobFailed("invalid_text")
    page = writer.pages[page_number - 1]
    box = page.cropbox
    # Notes already in that corner are not covered: each new one goes below the last.
    row = sum(1 for item in page.get("/Annots") or [] if item.get_object().get("/Subtype") == "/Text")
    top = float(box.top) - 12 - 26 * (row % 20)
    left = float(box.right) - 36
    writer.add_annotation(page_number - 1, Text(rect=(left, top - 24, left + 24, top), text=text.strip(), open=False))
    _save(writer, target)
    return count


def highlight(reader: Any, data: bytes, query: str, target: Path, report: Callable[[int], None]) -> tuple[int, int]:
    """Marks every place the words are found, using PDFium's own search for their boxes."""
    import pypdfium2
    from pypdf.annotations import Highlight
    from pypdf.generic import ArrayObject, FloatObject

    if not query.strip():
        raise JobFailed("invalid_query")
    writer = _writer(reader)
    count = len(writer.pages)
    found = 0
    document = pypdfium2.PdfDocument(data)
    try:
        for index in range(count):
            words = document[index].get_textpage()
            search = words.search(query.strip())
            while (hit := search.get_next()) is not None:
                boxes = [words.get_rect(item) for item in range(words.count_rects(*hit))]
                if not boxes:
                    continue
                found += 1
                if found > MAX_HIGHLIGHTS:
                    raise JobFailed("output_too_large")
                corners = [part for left, low, right, high in boxes
                           for part in (left, high, right, high, left, low, right, low)]
                outer = (min(box[0] for box in boxes), min(box[1] for box in boxes),
                         max(box[2] for box in boxes), max(box[3] for box in boxes))
                writer.add_annotation(index, Highlight(
                    rect=outer, quad_points=ArrayObject([FloatObject(part) for part in corners]),
                    highlight_color="ffe000", printing=True,
                ))
            report(10 + 80 * (index + 1) // count)
    finally:
        document.close()
    if not found:
        raise JobFailed("words_not_found")
    _save(writer, target)
    return count, found


def protect(reader: Any, password: str, target: Path) -> int:
    if len(password) < MIN_PASSWORD or len(password.encode()) > MAX_PASSWORD_BYTES:
        raise JobFailed("invalid_password")
    writer = _writer(reader)
    writer.encrypt(password, algorithm="AES-256")
    _save(writer, target)
    return len(writer.pages)


def unprotect(data: bytes, password: str, target: Path, limit: int) -> int:
    """A copy without a password, for someone who has the right to make one: the owner password, or a password that
    opens the file with nothing forbidden. Nothing is guessed and no restriction is bypassed."""
    from pypdf import PasswordType, PdfReader
    from pypdf.constants import UserAccessPermissions

    if not data.startswith(b"%PDF-"):
        raise JobFailed("not_a_pdf")
    reader = PdfReader(io.BytesIO(data), strict=False)
    if not reader.is_encrypted:
        raise JobFailed("not_protected")
    opened = reader.decrypt(password)
    if opened == PasswordType.NOT_DECRYPTED:
        raise JobFailed("wrong_password")
    if opened == PasswordType.USER_PASSWORD:
        needed = (UserAccessPermissions.PRINT | UserAccessPermissions.MODIFY | UserAccessPermissions.EXTRACT
                  | UserAccessPermissions.ADD_OR_MODIFY | UserAccessPermissions.ASSEMBLE_DOC)
        allowed = reader.user_access_permissions
        if allowed is None or allowed & needed != needed:
            raise JobFailed("owner_password_needed")
    if not 1 <= len(reader.pages) <= limit:
        raise JobFailed("too_many_pages" if len(reader.pages) else "damaged_pdf")
    writer = _writer(reader)
    _save(writer, target)
    return len(writer.pages)


def _save(writer: Any, target: Path) -> None:
    with target.open("wb") as handle:
        writer.write(handle)
