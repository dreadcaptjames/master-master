"""Small vector icons drawn with QPainter so they follow the active theme colours."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .theme_manager import theme_manager


def _pixmap(size: int, painter_fn, color: QColor) -> QPixmap:
    dpr = 2.0
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(color, 1.7)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    painter_fn(p, size, color)
    p.end()
    return pix


def _mastering(p: QPainter, s: int, c: QColor) -> None:   # sliders
    for i, x in enumerate((0.25, 0.5, 0.75)):
        p.drawLine(QPointF(s * x, s * 0.15), QPointF(s * x, s * 0.85))
        y = s * (0.35, 0.65, 0.45)[i]
        p.setBrush(c)
        p.drawEllipse(QPointF(s * x, y), s * 0.09, s * 0.09)
        p.setBrush(Qt.NoBrush)


def _analysis(p: QPainter, s: int, c: QColor) -> None:   # line chart
    path = QPainterPath(QPointF(s * 0.12, s * 0.75))
    for x, y in ((0.32, 0.45), (0.5, 0.58), (0.7, 0.25), (0.88, 0.38)):
        path.lineTo(QPointF(s * x, s * y))
    p.drawPath(path)
    p.drawLine(QPointF(s * 0.1, s * 0.88), QPointF(s * 0.9, s * 0.88))


def _candidates(p: QPainter, s: int, c: QColor) -> None:  # three bars
    for x, h in ((0.22, 0.45), (0.5, 0.7), (0.78, 0.55)):
        p.drawRoundedRect(QRectF(s * (x - 0.09), s * (0.88 - h), s * 0.18, s * h), 1.5, 1.5)


def _export(p: QPainter, s: int, c: QColor) -> None:      # tray with arrow
    p.drawLine(QPointF(s * 0.5, s * 0.12), QPointF(s * 0.5, s * 0.62))
    p.drawLine(QPointF(s * 0.32, s * 0.45), QPointF(s * 0.5, s * 0.63))
    p.drawLine(QPointF(s * 0.68, s * 0.45), QPointF(s * 0.5, s * 0.63))
    path = QPainterPath(QPointF(s * 0.15, s * 0.6))
    path.lineTo(QPointF(s * 0.15, s * 0.86))
    path.lineTo(QPointF(s * 0.85, s * 0.86))
    path.lineTo(QPointF(s * 0.85, s * 0.6))
    p.drawPath(path)


def _details(p: QPainter, s: int, c: QColor) -> None:     # chain of blocks
    for i in range(3):
        p.drawRoundedRect(QRectF(s * 0.12, s * (0.12 + i * 0.27), s * 0.3, s * 0.2), 1.5, 1.5)
        p.drawLine(QPointF(s * 0.52, s * (0.22 + i * 0.27)), QPointF(s * 0.88, s * (0.22 + i * 0.27)))


def _appearance(p: QPainter, s: int, c: QColor) -> None:  # half-filled circle
    r = QRectF(s * 0.15, s * 0.15, s * 0.7, s * 0.7)
    p.drawEllipse(r)
    p.setBrush(c)
    p.drawPie(r, 90 * 16, 180 * 16)


def _play(p: QPainter, s: int, c: QColor) -> None:
    p.setBrush(c)
    path = QPainterPath(QPointF(s * 0.3, s * 0.18))
    path.lineTo(QPointF(s * 0.82, s * 0.5))
    path.lineTo(QPointF(s * 0.3, s * 0.82))
    path.closeSubpath()
    p.drawPath(path)


def _pause(p: QPainter, s: int, c: QColor) -> None:
    p.setBrush(c)
    p.drawRoundedRect(QRectF(s * 0.25, s * 0.18, s * 0.17, s * 0.64), 1, 1)
    p.drawRoundedRect(QRectF(s * 0.58, s * 0.18, s * 0.17, s * 0.64), 1, 1)


def _stop(p: QPainter, s: int, c: QColor) -> None:
    p.setBrush(c)
    p.drawRoundedRect(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), 2, 2)


def _refresh(p: QPainter, s: int, c: QColor) -> None:
    r = QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6)
    p.drawArc(r, 40 * 16, 280 * 16)
    a = math.radians(40)
    tip = QPointF(s * 0.5 + s * 0.3 * math.cos(a), s * 0.5 - s * 0.3 * math.sin(a))
    p.drawLine(tip, tip + QPointF(-s * 0.2, -s * 0.02))
    p.drawLine(tip, tip + QPointF(s * 0.02, -s * 0.2))


def _info(p: QPainter, s: int, c: QColor) -> None:
    p.setBrush(c)
    p.setPen(Qt.NoPen)
    p.drawEllipse(QRectF(s * 0.34, s * 0.34, s * 0.32, s * 0.32))


def _warning(p: QPainter, s: int, c: QColor) -> None:
    p.setBrush(c)
    p.setPen(Qt.NoPen)
    path = QPainterPath(QPointF(s * 0.5, s * 0.12))
    path.lineTo(QPointF(s * 0.9, s * 0.86))
    path.lineTo(QPointF(s * 0.1, s * 0.86))
    path.closeSubpath()
    p.drawPath(path)
    p.setPen(QPen(QColor("#000000"), 1.6))
    p.drawLine(QPointF(s * 0.5, s * 0.4), QPointF(s * 0.5, s * 0.62))
    p.drawPoint(QPointF(s * 0.5, s * 0.74))


def _check(p: QPainter, s: int, c: QColor) -> None:
    p.setPen(QPen(c, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    path = QPainterPath(QPointF(s * 0.2, s * 0.52))
    path.lineTo(QPointF(s * 0.42, s * 0.74))
    path.lineTo(QPointF(s * 0.82, s * 0.28))
    p.drawPath(path)


SHAPES = {"Mastering": _mastering, "Analysis": _analysis, "Candidate Comparison": _candidates, "Export": _export,
          "Processing Details": _details, "Appearance": _appearance, "play": _play, "pause": _pause, "stop": _stop,
          "refresh": _refresh, "info": _info, "warning": _warning, "check": _check}


def icon(name: str, color_key: str = "text_muted", size: int = 18, active_key: str | None = "accent") -> QIcon:
    """Themed icon; ``active_key`` colours the checked/selected state."""
    tm = theme_manager()
    fn = SHAPES[name]
    ic = QIcon()
    ic.addPixmap(_pixmap(size, fn, tm.qcolor(color_key)), QIcon.Normal, QIcon.Off)
    if active_key:
        ic.addPixmap(_pixmap(size, fn, tm.qcolor(active_key)), QIcon.Normal, QIcon.On)
        ic.addPixmap(_pixmap(size, fn, tm.qcolor(active_key)), QIcon.Active, QIcon.On)
    ic.addPixmap(_pixmap(size, fn, tm.qcolor("border_strong")), QIcon.Disabled, QIcon.Off)
    return ic


def severity_icon(level: str) -> QIcon:
    key = {"warning": "warning", "error": "danger", "info": "text_muted", "ok": "success"}.get(level, "text_muted")
    shape = {"warning": "warning", "error": "warning", "ok": "check"}.get(level, "info")
    return icon(shape, key, 14, None)
