"""Draws the gallery pictures of the built-in templates with the real office engine. Development only.

    python scripts/assets/render_template_thumbnails.py "/path/to/Innovative Office AI.app" [writer|sheets|slides]
"""

import base64
import io
import os
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "apps/frontend/src/assets/templates"
WIDTH = 440


def picture(session: object, kind: str) -> Image.Image:
    def look(operation: str = "sharp", box: list[int] | None = None) -> Image.Image:
        if box:
            session.send("part", box=box)  # type: ignore[attr-defined]
        reply = session.send(operation)  # type: ignore[attr-defined]
        page = Image.open(io.BytesIO(base64.b64decode(reply["png"]))).convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", page.size, "white"), page).convert("RGB")

    first = look()
    if kind == "writer":  # without the drawn shadow of the page, and only the part with text
        return first.crop((50, 50, first.width - 50, int(first.height * 0.62)))
    if kind == "sheets":
        return first.crop((0, 0, int(first.width * 0.92), int(first.height * 0.72)))
    # A deck: the cover, and the next three slides in a row below it.
    gap, small = 24, (first.width - 48) // 3
    high = small * first.height // first.width
    sheet = Image.new("RGB", (first.width, first.height + gap + high), "#e2e5eb")
    sheet.paste(first, (0, 0))
    for index in range(3):
        sheet.paste(look(box=[index + 1, 0, 0, 0]).resize((small, high)), (index * (small + gap), first.height + gap))
    return sheet


def main() -> None:
    sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
    import django

    django.setup()
    from engine import mac_live, office_templates
    from engine.mac_bundle import bundle_paths

    helper, engine = bundle_paths(Path(sys.argv[1]).resolve(strict=True))
    helper = Path(os.environ.get("IOAI_TEST_HELPER", helper))
    mac_live.office.paths = lambda: (helper, engine)
    TARGET.mkdir(parents=True, exist_ok=True)
    for kind in sys.argv[2:] or office_templates.IDS:
        for name in office_templates.IDS[kind]:
            session = mac_live.Session(kind, "", 0, "plain", template=name)
            try:
                image = picture(session, kind)
            finally:
                session.close()
            image.thumbnail((WIDTH, WIDTH))
            image.quantize(64).save(TARGET / f"{name}.png", optimize=True)


if __name__ == "__main__":
    main()
