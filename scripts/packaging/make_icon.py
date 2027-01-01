"""Makes the application icon from the company logo the interface also shows, on a white disc.

Usage: python -I scripts/packaging/make_icon.py OUTPUT.ico|OUTPUT.icns
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

LOGO = Path(__file__).resolve().parents[2] / "apps" / "frontend" / "src" / "assets" / "logo.png"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def disc() -> Image.Image:
    """The logo with its square white background cut to a circle."""
    logo = Image.open(LOGO).convert("RGBA").resize((1024, 1024), Image.Resampling.LANCZOS)
    mask = Image.new("L", logo.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, logo.width - 1, logo.height - 1), fill=255)
    logo.putalpha(mask)
    return logo


def write(target: Path) -> None:
    if target.suffix == ".icns":
        # macOS leaves a margin around an icon: the disc fills 824 of 1024 points.
        canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
        canvas.alpha_composite(disc().resize((824, 824), Image.Resampling.LANCZOS), (100, 100))
        canvas.save(target, format="ICNS")
        return
    images = [disc().resize((size, size), Image.Resampling.LANCZOS) for size in SIZES]
    images[-1].save(target, format="ICO", sizes=[(size, size) for size in SIZES], append_images=images[:-1])


if __name__ == "__main__":
    write(Path(sys.argv[1]))
