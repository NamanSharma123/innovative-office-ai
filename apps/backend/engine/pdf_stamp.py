"""The watermark's words as a picture, drawn by the application itself.

Hindi letters join and reorder, which the worker's picture library cannot do. The words are typed by the user and no
file is read here, so this is not parsing. macOS draws them with its own text system; elsewhere only Latin letters can
be drawn, inside the worker.
"""

import sys
from pathlib import Path

from jobs.registry import JobFailed

_SIZE = 160.0
_MAX_WIDTH = 12_000


def draw(text: str, target: Path) -> bool:
    """White letters on black as a PNG. False where the worker has to draw them."""
    if sys.platform != "darwin":
        return False
    import AppKit  # type: ignore[import-untyped]
    import objc  # type: ignore[import-untyped]

    with objc.autorelease_pool():
        words = AppKit.NSAttributedString.alloc().initWithString_attributes_(text, {
            AppKit.NSFontAttributeName: AppKit.NSFont.boldSystemFontOfSize_(_SIZE),
            AppKit.NSForegroundColorAttributeName: AppKit.NSColor.whiteColor(),
        })
        size = words.size()
        width, height = int(size.width) + 20, int(size.height) + 20
        if not 20 < width <= _MAX_WIDTH:
            raise JobFailed("text_unsupported")
        create = AppKit.NSBitmapImageRep.alloc()
        bitmap = create.initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(  # noqa: E501
            None, width, height, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0
        )
        # The current drawing context belongs to this thread only.
        AppKit.NSGraphicsContext.saveGraphicsState()
        try:
            AppKit.NSGraphicsContext.setCurrentContext_(
                AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap)
            )
            AppKit.NSColor.blackColor().set()
            AppKit.NSRectFill(AppKit.NSMakeRect(0, 0, width, height))
            words.drawAtPoint_(AppKit.NSMakePoint(10, 10))
        finally:
            AppKit.NSGraphicsContext.restoreGraphicsState()
        data = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
        target.write_bytes(bytes(data))
    return True
