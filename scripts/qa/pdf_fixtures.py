"""Synthetic PDF and picture fixtures, and the developer-only service that accepts nothing else. Never packaged.

The product refuses user files for PDF work (engine.pdf_service). To exercise the real desktop application, a
developer script replaces the service class in its own process before the window starts. The replacement compares
the SHA-256 of every input with the files generated here and gives the worker a copy of the checked bytes, so
changing a file after the check changes nothing. No setting, option, environment variable or request does this.
"""

import hashlib
import io
import random
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pypdf
from PIL import Image, ImageDraw
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from engine.detect import detect
from engine.ocr_service import OcrService
from engine.pdf import MAX_INPUT_BYTES
from engine.pdf_service import PdfService
from jobs.registry import JobFailed, JobKind

HINDI_LINES = ["भारत सरकार, अभिलेख विभाग", "यह हिन्दी पाठ निकालने की जाँच है।", "Reference number 4821"]


def text_pdf(path: Path, widths: list[int], label: str, repeat: int = 40) -> Path:
    """Page n has width widths[n], so that page order can be recognised afterwards. Content is left uncompressed."""
    writer = pypdf.PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    reference = writer._add_object(font)
    for number, width in enumerate(widths, start=1):
        page = writer.add_blank_page(width=width, height=300)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): reference})
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 14 Tf 10 150 Td ({label} page {number}) Tj ET\n".encode() * repeat)
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/Title": f"Synthetic {label}"})
    with path.open("wb") as handle:
        writer.write(handle)
    return path


def photo(seed: int) -> Image.Image:
    """A picture with enough detail that JPEG quality makes a measurable difference."""
    noise = random.Random(seed)  # noqa: S311 - fixture content, not security
    image = Image.frombytes("RGB", (600, 400), noise.randbytes(600 * 400 * 3))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 560, 160), fill=(20, 90, 160))
    return image


def text_to_pdf(folder: Path, name: str, lines: list[str]) -> Path | None:
    """Made by the installed LibreOffice from text written here, so that Hindi is shaped as in real documents."""
    engine = detect()
    if engine.program is None or not engine.soffice.is_file():
        return None
    source = folder / f"{name}.txt"
    source.write_text("\n".join(lines), encoding="utf-8")
    command = [
        str(engine.soffice), f"-env:UserInstallation={(folder / 'lo-profile').as_uri()}", "--headless",
        "--norestore", "--infilter=Text (encoded):UTF8", "--convert-to", "pdf", "--outdir", str(folder), str(source),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=180)  # noqa: S603 - fixed program and our file
    target = folder / f"{name}.pdf"
    return target if target.is_file() else None


def build(folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "report": text_pdf(folder / "report.pdf", [200, 210, 220, 230], "Report"),
        "annex": text_pdf(folder / "annex.pdf", [300, 310], "Annex"),
        "big": text_pdf(folder / "big.pdf", [200] * 2000, "Big", repeat=200),
        "photos": folder / "photos.pdf",
        "png": folder / "picture.png",
        "jpg": folder / "photo.jpg",
        "damaged": folder / "damaged.pdf",
        "locked": folder / "locked.pdf",
    }
    photo(1).save(files["photos"], "PDF", save_all=True, append_images=[photo(2)], quality=95)
    photo(3).save(files["png"], "PNG")
    photo(4).save(files["jpg"], "JPEG", quality=90)
    files["damaged"].write_bytes(b"%PDF-1.7\n" + b"not a real document " * 20)
    writer = pypdf.PdfWriter()
    writer.append(pypdf.PdfReader(io.BytesIO(files["annex"].read_bytes())))
    writer.encrypt("fixture-only", algorithm="RC4-128")
    with files["locked"].open("wb") as handle:
        writer.write(handle)
    hindi = text_to_pdf(folder, "hindi", HINDI_LINES)
    if hindi is not None:
        files["hindi"] = hindi
    return files


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checked_copies(items: list[Any], staging: Path, accepted: frozenset[str]) -> list[str]:
    """Copies of the inputs, made from the very bytes whose digest was found among the fixtures."""
    checked = []
    for number, item in enumerate(items):
        source = Path(str(item))
        try:
            with source.open("rb") as handle:
                data = handle.read(MAX_INPUT_BYTES + 1)
        except OSError as error:
            raise JobFailed("input_unreadable") from error
        if digest(data) not in accepted:
            raise JobFailed("not_a_test_fixture")
        copy = staging / f"input-{number}{source.suffix.lower()}"
        copy.write_bytes(data)
        checked.append(str(copy))
    return checked


class FixturePdfService(PdfService):
    test_only = True

    def __init__(self, temp_root: Path, accepted: frozenset[str]) -> None:
        super().__init__(temp_root)
        self.enabled = True
        self._accepted = accepted

    def _worker(
        self, job_id: str, params: dict[str, Any], stop: threading.Event, timeout: float,
        report: Callable[[int], None],
    ) -> dict[str, Any]:
        checked = checked_copies(params["inputs"], Path(str(params["staging"])), self._accepted)
        return super()._worker(job_id, {**params, "inputs": checked}, stop, timeout, report)


class FixtureOcrService(OcrService):
    test_only = True

    def __init__(self, temp_root: Path, language_dir: Path, accepted: frozenset[str]) -> None:
        super().__init__(temp_root, language_dir)
        self.enabled = True
        self._accepted = accepted

    def _worker(
        self, kind: JobKind, job_id: str, params: dict[str, Any], stop: threading.Event, timeout: float,
        report: Callable[[int], None],
    ) -> dict[str, Any]:
        [checked] = checked_copies([params["image"]], Path(str(params["staging"])), self._accepted)
        return super()._worker(kind, job_id, {**params, "image": checked}, stop, timeout, report)


def install(files: dict[str, Path], language_data: Path | None = None) -> None:
    """Replaces the service classes used by this process's next application start."""
    from ioai_launcher import storage

    accepted = frozenset(digest(path.read_bytes()) for path in files.values())

    def pdf(temp_root: Path, boundary: Any = None) -> PdfService:
        return FixturePdfService(temp_root, accepted)

    def ocr(temp_root: Path, language_dir: Path, boundary: Any = None) -> OcrService:
        return FixtureOcrService(temp_root, language_data or language_dir, accepted)

    vars(storage)["PdfService"] = pdf
    vars(storage)["OcrService"] = ocr
