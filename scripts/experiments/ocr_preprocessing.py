"""EXPERIMENT. Which preprocessing helps Tesseract on GENERATED pages? Not product code.

  python scripts/experiments/ocr_preprocessing.py <report folder> <folder with hin.traineddata>

Pages are typeset by LibreOffice and damaged by this script, so the figures compare methods with each other. They
are not the accuracy to expect on real scans or photographs.
"""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "scripts/qa")]

import django  # noqa: E402

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
django.setup()

from ocr_dev_mode import SAMPLES, error_rate  # noqa: E402
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps  # noqa: E402

from engine.ocr import find_tesseract  # noqa: E402


def word_error_rate(expected: str, actual: str) -> float:
    a, b = expected.split(), actual.split()
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, start=1):
        current = [i]
        for j, right in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1] / max(1, len(a))


# ---- damage -------------------------------------------------------------------------------------------------------
def scaled(image: Image.Image, factor: float) -> Image.Image:
    return image.resize((round(image.width * factor), round(image.height * factor)), Image.Resampling.BILINEAR)


def tilted(image: Image.Image, angle: float) -> Image.Image:
    return image.rotate(angle, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC)


def noisy(image: Image.Image, share: float = 0.02) -> Image.Image:
    source = random.Random(7)  # noqa: S311 - repeatable damage
    result = image.copy()
    for _ in range(int(image.width * image.height * share)):
        result.putpixel((source.randrange(image.width), source.randrange(image.height)), source.choice((0, 255)))
    return result


def shaded(image: Image.Image) -> Image.Image:
    """Uneven light, as a photograph of a page has."""
    ramp = Image.linear_gradient("L").rotate(90).resize(image.size)
    return ImageChops.multiply(image, ramp.point(lambda v: 90 + v * 165 // 255))


DAMAGE = {
    "clean": lambda i: i,
    "res75": lambda i: scaled(i, 0.75),
    "res60": lambda i: scaled(i, 0.60),
    "res50": lambda i: scaled(i, 0.50),
    "tilt3": lambda i: tilted(i, 3),
    "noise": noisy,
    "shade": shaded,
    "faint": lambda i: ImageEnhance.Contrast(i.filter(ImageFilter.GaussianBlur(0.8))).enhance(0.5),
    "poor_scan": lambda i: ImageEnhance.Contrast(tilted(scaled(i, 0.5), 1.5).filter(ImageFilter.GaussianBlur(0.8)))
    .enhance(0.6),
}


# ---- repair -------------------------------------------------------------------------------------------------------
def skew_angle(image: Image.Image) -> float:
    """The turn that makes text lines most distinct: greatest variation between the darkness of the rows."""
    small = ImageOps.invert(image)
    small.thumbnail((800, 800))
    best = (-1.0, 0.0)
    for step in range(-20, 21):
        angle = step / 4
        rows = list(small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=0)
                    .resize((1, small.height), Image.Resampling.BOX).tobytes())
        mean = sum(rows) / len(rows)
        spread = sum((value - mean) ** 2 for value in rows)
        if spread > best[0]:
            best = (spread, angle)
    return best[1]


def deskew(image: Image.Image) -> Image.Image:
    angle = skew_angle(image)
    return image if abs(angle) < 0.25 else tilted(image, angle)


def flatten(image: Image.Image) -> Image.Image:
    """Removes uneven light: the page minus its own very blurred copy."""
    paper = image.filter(ImageFilter.GaussianBlur(25))
    return ImageOps.invert(ImageChops.subtract(paper, image))


def upscale(image: Image.Image, factor: int) -> Image.Image:
    return image.resize((image.width * factor, image.height * factor), Image.Resampling.LANCZOS)


REPAIR = {
    "none": lambda i: i,
    "x2": lambda i: upscale(i, 2),
    "contrast": ImageOps.autocontrast,
    "median": lambda i: i.filter(ImageFilter.MedianFilter(3)),
    "flatten": flatten,
    "deskew": deskew,
    "deskew_flatten": lambda i: flatten(deskew(i)),
    "x2_sharpen": lambda i: upscale(i, 2).filter(ImageFilter.UnsharpMask(radius=2, percent=150)),
}


def main() -> int:
    out, language_dir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    program = find_tesseract()
    if program is None:
        raise SystemExit("Tesseract not found")
    work = Path(tempfile.mkdtemp(prefix="ioai-ocrx-"))
    models = work / "tessdata"
    models.mkdir()
    shutil.copy(program / "tessdata" / "eng.traineddata", models)
    shutil.copy(language_dir / "hin.traineddata", models)

    import ocr_dev_mode

    files = ocr_dev_mode.build(work / "fixtures")
    rows = []

    def read(image: Image.Image, language: str, psm: int) -> tuple[str, float]:
        image.save(work / "page.png")
        started = time.monotonic()
        done = subprocess.run(  # noqa: S603 - installed program, our own files
            [str(program / "tesseract.exe"), str(work / "page.png"), "stdout", "--tessdata-dir", str(models), "-l",
             language, "--psm", str(psm)],
            capture_output=True, check=False, env={**os.environ, "OMP_THREAD_LIMIT": "1"}, timeout=120,
        )
        return done.stdout.decode("utf-8", errors="replace"), time.monotonic() - started

    for name, (language, lines) in SAMPLES.items():
        expected = "\n".join(lines)
        clean = Image.open(files[name]).convert("L")
        for damage, spoil in DAMAGE.items():
            page = spoil(clean)
            for repair, mend in REPAIR.items():
                started = time.monotonic()
                mended = mend(page)
                prepare = time.monotonic() - started
                for psm in (3, 6):
                    text, seconds = read(mended, language, psm)
                    rows.append({
                        "sample": name, "damage": damage, "repair": repair, "psm": psm, "language": language,
                        "cer": round(error_rate(expected, text), 4), "wer": round(word_error_rate(expected, text), 4),
                        "seconds": round(prepare + seconds, 2),
                    })
            print(name, damage, flush=True)
        # The order of the two languages, on the mixed page only.
        if name == "mixed":
            for damage, spoil in DAMAGE.items():
                text, seconds = read(spoil(clean), "eng+hin", 3)
                rows.append({"sample": name, "damage": damage, "repair": "none", "psm": 3, "language": "eng+hin",
                             "cer": round(error_rate(expected, text), 4),
                             "wer": round(word_error_rate(expected, text), 4), "seconds": round(seconds, 2)})
    (out / "ocr-preprocessing.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)

    def mean(selected: list[dict[str, object]], key: str) -> float:
        return sum(float(r[key]) for r in selected) / len(selected)  # type: ignore[arg-type]

    base = [r for r in rows if r["language"] != "eng+hin"]
    print("\nmean CER / WER over all samples and damage, by repair and page mode")
    for repair in REPAIR:
        for psm in (3, 6):
            chosen = [r for r in base if r["repair"] == repair and r["psm"] == psm]
            print(f"{repair:15} psm{psm}  {mean(chosen, 'cer'):.3f} / {mean(chosen, 'wer'):.3f}  "
                  f"{mean(chosen, 'seconds'):.2f}s")
    print("\nCER by damage: current (none, psm3) against the best single setting per damage")
    for damage in DAMAGE:
        group = [r for r in base if r["damage"] == damage]
        current = mean([r for r in group if r["repair"] == "none" and r["psm"] == 3], "cer")
        options = {(rep, psm): mean([r for r in group if r["repair"] == rep and r["psm"] == psm], "cer")
                   for rep in REPAIR for psm in (3, 6)}
        best = min(options, key=options.__getitem__)
        print(f"{damage:10} {current:.3f} -> {options[best]:.3f} {best}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
