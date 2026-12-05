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
from engine.pdf import MAX_INPUT_BYTES
from engine.pdf_service import PdfService
from jobs.registry import JobFailed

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


def hindi_pdf(folder: Path) -> Path | None:
    """Made by the installed LibreOffice from text written here, so that the Hindi is shaped as real documents are."""
    engine = detect()
    if engine.state != "ready" and not (engine.program and engine.soffice.is_file()):
        return None
    source = folder / "hindi.txt"
    source.write_text("\n".join(HINDI_LINES), encoding="utf-8")
    command = [
        str(engine.soffice), f"-env:UserInstallation={(folder / 'lo-profile').as_uri()}", "--headless",
        "--norestore", "--infilter=Text (encoded):UTF8", "--convert-to", "pdf", "--outdir", str(folder), str(source),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=180)  # noqa: S603 - fixed program and our file
    target = folder / "hindi.pdf"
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
    hindi = hindi_pdf(folder)
    if hindi is not None:
        files["hindi"] = hindi
    return files


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
        staging = Path(str(params["staging"]))
        checked = []
        for number, item in enumerate(params["inputs"]):
            source = Path(str(item))
            try:
                with source.open("rb") as handle:
                    data = handle.read(MAX_INPUT_BYTES + 1)
            except OSError as error:
                raise JobFailed("input_unreadable") from error
            if digest(data) not in self._accepted:
                raise JobFailed("not_a_test_fixture")
            copy = staging / f"input-{number}{source.suffix.lower()}"
            copy.write_bytes(data)
            checked.append(str(copy))
        return super()._worker(job_id, {**params, "inputs": checked}, stop, timeout, report)


def install(files: dict[str, Path]) -> None:
    """Replaces the service class used by this process's next application start."""
    from ioai_launcher import storage

    accepted = frozenset(digest(path.read_bytes()) for path in files.values())

    def factory(temp_root: Path) -> PdfService:
        return FixturePdfService(temp_root, accepted)

    vars(storage)["PdfService"] = factory
