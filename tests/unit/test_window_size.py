"""The Windows window opens whole on a small or enlarged screen."""

import pytest

from ioai_launcher.shell import fitted


@pytest.mark.parametrize(("area", "dpi", "expected"), [
    ((0, 0, 1920, 1040), 96, (1280, 820, 320, 110)),
    ((0, 0, 1024, 720), 96, (1024, 720, 0, 0)),
    ((0, 0, 1920, 1040), 144, (1280, 693, 0, 0)),
    ((60, 0, 1366, 768), 96, (1280, 768, 73, 0)),
    ((0, 0, 400, 300), 96, (520, 560, 0, 0)),
])
def test_it_fits_between_the_edges(area, dpi, expected) -> None:
    place = fitted(area, dpi)
    assert (place["width"], place["height"], place["x"], place["y"]) == expected
