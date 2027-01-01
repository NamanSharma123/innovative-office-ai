"""Developer and test step, needs the internet: gets the Hindi recognition data and the translation models.

    python scripts/dev/fetch_language_files.py <new or earlier output folder> [--recognition-only]

Sources and licences: docs/adr/0007-offline-translation.md and docs/DEVELOPMENT.md. Every download must match its pinned
SHA-256, and the converted models must match the pins in `engine/translate.py`. The product never runs this and never
downloads anything. Needs the packages of `requirements/runtime.lock`.
"""

import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop")]

from engine import ocr, translate  # noqa: E402

HINDI = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/hin.traineddata"
HINDI_LICENSE = ("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/LICENSE",
                 "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")
MODELS = {
    "en-hi": ("https://object.pouta.csc.fi/Tatoeba-MT-models/eng-hin/opus+bt-2021-04-10.zip",
              "3988f1d0a82aaeed4e4bf0ca914312cf8f37008be3c3f0a8d67f83cdbf8d1121"),
    "hi-en": ("https://object.pouta.csc.fi/OPUS-MT-models/hi-en/opus-2019-12-18.zip",
              "8e8279b46a1803235b79402562d3af9ad356405648d2411beb7ed6043e05a9c9"),
}


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def download(url: str, expected: str, target: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as reply, target.open("wb") as handle:  # noqa: S310 - fixed https
        shutil.copyfileobj(reply, handle, 1024 * 1024)
    if digest(target) != expected:
        target.unlink()
        raise SystemExit(f"the download is not the published file: {url}")


def convert(direction: str, output: Path) -> None:
    url, expected = MODELS[direction]
    with tempfile.TemporaryDirectory() as raw:
        archive, source = Path(raw) / "model.zip", Path(raw) / "source"
        download(url, expected, archive)
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(source)   # the archive is the pinned one; zipfile keeps names inside the folder
        archive.unlink()
        shutil.rmtree(output / direction, ignore_errors=True)
        subprocess.run(  # noqa: S603 - this interpreter, fixed arguments
            [sys.executable, "-I", "-m", "ctranslate2.converters.opus_mt", "--model_dir", str(source),
             "--output_dir", str(output / direction), "--quantization", "int8"], check=True,
        )
        for name in ("source.spm", "target.spm", "LICENSE", "LICENSE-CC-BY-4.0", "README.md"):
            shutil.copyfile(source / name, output / direction / name)
        # The pinned files were converted on Windows, where the converter ends lines its own way.
        for name in ("config.json", "shared_vocabulary.json"):
            text = (output / direction / name).read_bytes().replace(b"\r\n", b"\n")
            (output / direction / name).write_bytes(text.replace(b"\n", b"\r\n"))


def main() -> int:
    if len(sys.argv) not in (2, 3) or sys.argv[2:] not in ([], ["--recognition-only"]):
        raise SystemExit(__doc__)
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    hindi = output / "hin.traineddata"
    if not hindi.is_file() or digest(hindi) != ocr.APP_LANGUAGE_DATA["hin"]:
        download(HINDI, ocr.APP_LANGUAGE_DATA["hin"], hindi)
    terms = output / "LICENSE"
    if not terms.is_file() or digest(terms) != HINDI_LICENSE[1]:
        download(*HINDI_LICENSE, terms)
    print("recognition data: ready")
    if len(sys.argv) == 3:
        return 0
    failed = False
    for direction, files in translate.MODELS.items():
        if not translate.verified(output, direction):
            convert(direction, output)
        ready = translate.verified(output, direction)
        print(f"translation {direction}:", "ready" if ready else "NOT the pinned files")
        if not ready:
            failed = True
            for name, expected in files.items():
                found = digest(output / direction / name) if (output / direction / name).is_file() else "missing"
                print("  ", name, "same" if found == expected else found)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
