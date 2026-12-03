"""Draws the application icon (an original mark: a page on an indigo tile) with the standard library only.

Usage: python -I scripts/packaging/make_icon.py OUTPUT.ico
"""

import struct
import sys
import zlib
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)
_TILE, _PAGE, _FOLD, _LINE, _CLEAR = (0x33, 0x39, 0x8F, 255), (255, 255, 255, 255), (0xAA, 0xB2, 0xFF, 255), (
    0x33, 0x39, 0x8F, 255), (0, 0, 0, 0)


def colour(x: float, y: float) -> tuple[int, int, int, int]:
    """The icon in unit coordinates."""
    radius = 0.2
    dx, dy = max(radius - x, 0, x - (1 - radius)), max(radius - y, 0, y - (1 - radius))
    if dx * dx + dy * dy > radius * radius:
        return _CLEAR
    if 0.27 <= x <= 0.73 and 0.18 <= y <= 0.82:
        fold = (x - 0.55) - (y - 0.18)
        if x > 0.55 and y < 0.36:
            return _TILE if fold > 0 else _FOLD
        if 0.35 <= x <= 0.65 and any(top <= y <= top + 0.05 for top in (0.46, 0.57, 0.68)):
            return _LINE
        return _PAGE
    return _TILE


def png(size: int) -> bytes:
    samples = 4
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        for column in range(size):
            points = [
                colour((column + (i + 0.5) / samples) / size, (row + (j + 0.5) / samples) / size)
                for i in range(samples) for j in range(samples)
            ]
            alpha = sum(point[3] for point in points)
            rows += bytes(
                (round(sum(p[c] * p[3] for p in points) / alpha) if alpha else 0) for c in range(3)
            ) + bytes((round(alpha / len(points)),))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(
        b"IEND", b"")


def ico() -> bytes:
    images = [png(size) for size in SIZES]
    offset = 6 + 16 * len(images)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    for size, image in zip(SIZES, images, strict=True):
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    return bytes(directory) + b"".join(images)


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(ico())
