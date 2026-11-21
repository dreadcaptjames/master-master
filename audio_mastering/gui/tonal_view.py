"""Broad tonal-balance difference between the original and the master.

Both spectra are normalised to their own total energy before the difference
is taken, so the display shows tonal change rather than level change.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme_manager import theme_manager


SHORT_NAMES = {"Low-mid": "LoMid", "Upper-mid": "UpMid", "Presence": "Pres.", "Brilliance": "Brill."}


class TonalView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.diff: dict[str, float] = {}
        self.reference: Optional[dict[str, float]] = None
        self.range_db = 3.0
        self.setToolTip("Change in relative energy per frequency region (master minus original, each normalised "
                        "to its own total energy). Markers show the reference's difference from the original.")
        theme_manager().changed.connect(self.update)

    def set_data(self, diff: dict[str, float], reference: Optional[dict[str, float]] = None) -> None:
        self.diff = dict(diff or {})
        self.reference = reference
        values = [abs(v) for v in self.diff.values()] + [abs(v) for v in (reference or {}).values()]
        self.range_db = max(3.0, min(12.0, (max(values) if values else 0) + 1.0))
        self.update()

    def paintEvent(self, event):
        tm = theme_manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), tm.qcolor("panel_bg"))
        r = QRectF(44, 14, max(10, self.width() - 56), max(10, self.height() - 48))
        if not self.diff:
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(self.rect(), Qt.AlignCenter, "Tonal comparison appears after mastering")
            p.end()
            return
        zero = r.center().y()
        p.setFont(tm.font(0.8))
        for v in (-self.range_db, -self.range_db / 2, 0, self.range_db / 2, self.range_db):
            y = zero - v / self.range_db * r.height() / 2
            p.setPen(QPen(tm.qcolor("chart_grid" if v else "border_strong"), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(QRectF(0, y - 8, 40, 16), Qt.AlignRight | Qt.AlignVCenter, f"{v:+.1f}")
        names = list(self.diff)
        bw = r.width() / len(names)
        for i, name in enumerate(names):
            v = self.diff[name]
            h = v / self.range_db * r.height() / 2
            color = tm.qcolor("status_applied") if abs(v) < 1.5 else tm.qcolor("status_flagged")
            rect = QRectF(r.left() + i * bw + bw * 0.2, zero - max(h, 0), bw * 0.6, abs(h))
            p.fillRect(rect, color)
            p.setPen(tm.qcolor("text"))
            text = name
            if p.fontMetrics().horizontalAdvance(text) > bw - 4:
                text = SHORT_NAMES.get(name, name)
            if p.fontMetrics().horizontalAdvance(text) > bw - 2:
                text = p.fontMetrics().elidedText(text, Qt.ElideRight, int(bw - 2))
            p.drawText(QRectF(r.left() + i * bw, r.bottom() + 4, bw, 16), Qt.AlignCenter, text)
            p.setPen(tm.qcolor("text_muted"))
            ty = zero - h - 14 if v >= 0 else zero - h + 2
            p.drawText(QRectF(r.left() + i * bw, ty, bw, 14), Qt.AlignCenter, f"{v:+.1f}")
            if self.reference and name in self.reference:
                rv = self.reference[name]
                y = zero - rv / self.range_db * r.height() / 2
                p.setPen(QPen(tm.qcolor("accent"), 2))
                p.drawLine(QPointF(r.left() + i * bw + bw * 0.1, y), QPointF(r.left() + (i + 1) * bw - bw * 0.1, y))
        p.end()
