"""Generate application icons (PNG sizes, Windows .ico, macOS .icns).

Run: python scripts/make_icons.py   (requires PySide6)
The ICO and ICNS containers embed PNG images, which both formats support.
"""

from __future__ import annotations

import io
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "icons"
SIZES = [16, 24, 32, 48, 64, 128, 256, 512, 1024]


def render_png(size: int) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256.0
    rect = QRectF(8 * s, 8 * s, 240 * s, 240 * s)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0, QColor("#1b2d50"))
    grad.setColorAt(1, QColor("#0b1424"))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(rect, 52 * s, 52 * s)
    # stylised waveform with a limiter ceiling line
    path = QPainterPath()
    import math

    cx0, cx1, cy = 40 * s, 216 * s, 136 * s
    n = 120
    for i in range(n + 1):
        x = cx0 + (cx1 - cx0) * i / n
        env = math.sin(math.pi * i / n) ** 0.7
        y = cy - 62 * s * env * math.sin(i * 0.9) * (0.55 + 0.45 * math.sin(i * 0.17))
        path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
    pen = QPen(QColor("#3fc1b0"), max(1.0, 9 * s))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    ceil_pen = QPen(QColor("#c8a46a"), max(1.0, 7 * s))
    ceil_pen.setCapStyle(Qt.RoundCap)
    p.setPen(ceil_pen)
    p.drawLine(QPointF(40 * s, 66 * s), QPointF(216 * s, 66 * s))
    p.drawLine(QPointF(40 * s, 206 * s), QPointF(216 * s, 206 * s))
    p.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def write_ico(path: Path, images: dict[int, bytes]) -> None:
    sizes = [x for x in (16, 24, 32, 48, 64, 128, 256) if x in images]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    entries, blobs = b"", b""
    offset = 6 + 16 * len(sizes)
    for size in sizes:
        data = images[size]
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    path.write_bytes(header + entries + blobs)


def write_icns(path: Path, images: dict[int, bytes]) -> None:
    types = {16: b"icp4", 32: b"icp5", 64: b"icp6", 128: b"ic07", 256: b"ic08", 512: b"ic09", 1024: b"ic10"}
    chunks = b""
    for size, code in types.items():
        if size in images:
            data = images[size]
            chunks += code + struct.pack(">I", len(data) + 8) + data
    path.write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    OUT.mkdir(parents=True, exist_ok=True)
    images = {size: render_png(size) for size in SIZES}
    for size in (16, 32, 48, 64, 128, 256, 512):
        (OUT / f"app_{size}.png").write_bytes(images[size])
    (OUT / "app.png").write_bytes(images[256])
    write_ico(OUT / "app.ico", images)
    write_icns(OUT / "app.icns", images)
    print(f"Icons written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
