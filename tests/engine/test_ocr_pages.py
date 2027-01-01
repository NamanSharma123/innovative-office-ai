"""What happens to a page picture before it is read. Generated pictures only; no recognition program is needed."""

import random
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from engine import ocr
from jobs.registry import JobFailed


def page() -> Image.Image:
    picture = Image.new("L", (1000, 700), 255)
    draw, font = ImageDraw.Draw(picture), ImageFont.load_default(size=36)
    for row in range(8):
        draw.text((80, 60 + row * 70), "The quick brown fox jumps over it", font=font, fill=0)
    return picture


def prepared(picture: Image.Image, folder: Path, **options: Any) -> list[Image.Image]:
    source = folder / "page.png"
    picture.save(source)
    return [Image.open(path).convert("L") for path in ocr.variants(source, folder, **options)]


@pytest.mark.parametrize("angle", [-7, -2.5, 0, 1.2, 6])
def test_the_lean_of_a_page_is_measured(angle: float) -> None:
    leaning = page().rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    assert ocr.skew(leaning) == pytest.approx(-angle, abs=0.35)


def test_speckle_is_removed_and_letters_stay(tmp_path: Path) -> None:
    clean, speckled = page(), page()
    dots = speckled.load()
    assert dots is not None
    random.seed(3)
    for _ in range(9_000):
        dots[random.randrange(1000), random.randrange(700)] = 0  # noqa: S311
    margin = (0, 640, 1000, 700)   # no text here, so every dark dot is speckle
    original, _, median = prepared(speckled, tmp_path)
    before, after = (sum(picture.crop(margin).histogram()[:128]) for picture in (original, median))
    assert before > 500
    assert after < before / 20
    letters = [sum(picture.histogram()[:128]) for picture in (clean, median)]
    assert letters[1] == pytest.approx(letters[0], rel=0.25)


def test_uneven_light_is_evened_out(tmp_path: Path) -> None:
    shadow = Image.linear_gradient("L").resize((1000, 700)).point(lambda value: 60 + value // 2)
    original, flat, _ = prepared(ImageChops.multiply(page(), shadow), tmp_path)
    places = [(20, 20), (20, 350), (20, 680)]
    dark, even = ([int(picture.getpixel(place)) for place in places]  # type: ignore[arg-type]
                  for picture in (original, flat))
    assert max(dark) - min(dark) > 90
    assert min(even) > 235


def test_only_the_marked_part_is_kept(tmp_path: Path) -> None:
    region = {"left": 0.1, "top": 0.5, "width": 0.4, "height": 0.25}
    assert {picture.size for picture in prepared(page(), tmp_path, region=region)} == {(400, 175)}
    for wrong in ({**region, "width": 1}, {**region, "height": 0.001}, {**region, "left": -0.1}):
        with pytest.raises(JobFailed, match="invalid_region"):
            prepared(page(), tmp_path, region=wrong)


def test_certainty_counts_letters_and_lists_weak_words() -> None:
    rows = ["header", *("\t".join(["5", "1", "1", "1", "1", str(n), "0", "0", "9", "9", sure, word])
                        for n, (word, sure) in enumerate((("certain", "95"), ("wom", "35")), start=1))]
    assert ocr.average("\n".join(rows)) == pytest.approx((95 * 7 + 35 * 3) / 10)
    assert ocr.certainty("\n".join(rows))[2] == ["wom"]
    assert ocr.average("header") == 0
