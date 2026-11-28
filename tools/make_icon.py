"""Draw the application icon and write app.ico next to the sources.

Run from the project root:  .venv\\Scripts\\python.exe tools\\make_icon.py
The icon is drawn as vectors at every size, so small sizes stay crisp.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
ROOT = Path(__file__).resolve().parent.parent


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 256, size / 256)

    # Tile: deep navy, slightly lighter towards the top-left.
    tile = QLinearGradient(QPointF(0, 0), QPointF(256, 256))
    tile.setColorAt(0, QColor("#17395f"))
    tile.setColorAt(1, QColor("#081523"))
    p.setPen(Qt.NoPen)
    p.setBrush(tile)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 58, 58)

    # Small sizes need heavier strokes to stay readable.
    small = size <= 24
    band = 26 if small else 20
    cup_w, cup_h = (50, 84) if small else (44, 80)

    # Headband.
    arc = QPainterPath()
    box = QRectF(52, 58, 152, 152)
    arc.arcMoveTo(box, -8)
    arc.arcTo(box, -8, 196)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor("#eef5ff"), band, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(arc)

    # Ear cups.
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#eef5ff"))
    for cx in (58, 198):
        p.drawRoundedRect(QRectF(cx - cup_w / 2, 132, cup_w, cup_h), 20, 20)

    # The cyan light ring of the headset, on the right cup.
    p.setBrush(QColor("#22b8ff"))
    ring_w = 18 if small else 14
    p.drawRoundedRect(QRectF(198 + cup_w / 2 - ring_w - 6, 144, ring_w, cup_h - 24), ring_w / 2, ring_w / 2)
    p.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def dib_bytes(image: QImage) -> bytes:
    """32-bit BMP payload as stored inside .ico files (XOR bitmap + AND mask)."""
    size = image.width()
    image = image.convertToFormat(QImage.Format_ARGB32)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    rows = []
    for y in range(size - 1, -1, -1):
        row = bytearray()
        for x in range(size):
            c = image.pixelColor(x, y)
            row += bytes((c.blue(), c.green(), c.red(), c.alpha()))
        rows.append(bytes(row))
    mask_row = bytes(((size + 31) // 32) * 4)
    return header + b"".join(rows) + mask_row * size


def main() -> int:
    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - Qt needs an application for painting
    entries = []
    for size in SIZES:
        image = draw(size)
        entries.append((size, png_bytes(image) if size >= 256 else dib_bytes(image)))
    out = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
    offset = 6 + 16 * len(entries)
    for size, blob in entries:
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    for _, blob in entries:
        out += blob
    target = ROOT / "app.ico"
    target.write_bytes(bytes(out))
    print(f"wrote {target} ({len(out)} bytes, sizes {', '.join(map(str, SIZES))})")
    if len(sys.argv) > 1:  # optional preview strip for a quick look
        strip = QImage(256 + 64 + 32 + 16 + 50, 256, QImage.Format_ARGB32)
        strip.fill(QColor("#1e1e1e"))
        p = QPainter(strip)
        x = 0
        for size in (256, 64, 32, 16):
            p.drawImage(x, 0, draw(size))
            x += size + 12
        p.end()
        strip.save(sys.argv[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
