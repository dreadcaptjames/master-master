"""40-band spectrum display following the playback position."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme_manager import theme_manager

FLOOR_DB = -84.0
TOP_DB = 0.0


class SpectrumView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.levels = np.full(40, FLOOR_DB)
        self.peaks = np.full(40, FLOOR_DB)
        self.centres = 20.0 * (1000.0 ** ((np.arange(40) + 0.5) / 40))
        self.caption = ""
        self.setToolTip("Spectrum of the audible source at the playback position (40 logarithmic bands, "
                        "sine-referenced dBFS). Thin lines show peak hold.")
        theme_manager().changed.connect(self.update)

    def set_data(self, levels: np.ndarray, peaks: np.ndarray, centres: np.ndarray, caption: str = "") -> None:
        self.levels, self.peaks, self.centres = np.asarray(levels), np.asarray(peaks), np.asarray(centres)
        self.caption = caption
        self.update()

    def clear(self) -> None:
        self.levels[:] = FLOOR_DB
        self.peaks[:] = FLOOR_DB
        self.caption = ""
        self.update()

    def paintEvent(self, event):
        tm = theme_manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), tm.qcolor("waveform_bg"))
        left, bottom_pad, top_pad = 40, 20, 8
        r = QRectF(left, top_pad, max(10, self.width() - left - 8), max(10, self.height() - top_pad - bottom_pad))
        p.setFont(tm.font(0.8))
        for dbv in range(0, int(FLOOR_DB) - 1, -12):
            y = r.top() + (TOP_DB - dbv) / (TOP_DB - FLOOR_DB) * r.height()
            p.setPen(QPen(tm.qcolor("chart_grid"), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(QRectF(0, y - 8, left - 6, 16), Qt.AlignRight | Qt.AlignVCenter, f"{dbv}")
        n = len(self.levels)
        lo, hi = math.log10(20.0), math.log10(20000.0)
        for f, text in ((50, "50"), (100, "100"), (200, "200"), (500, "500"), (1000, "1k"), (2000, "2k"),
                        (5000, "5k"), (10000, "10k")):
            x = r.left() + (math.log10(f) - lo) / (hi - lo) * r.width()
            p.setPen(QPen(tm.qcolor("chart_grid"), 1))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(QPointF(x - 8, r.bottom() + 14), text)
        bw = r.width() / n
        grad = QLinearGradient(0, r.bottom(), 0, r.top())
        grad.setColorAt(0.0, tm.qcolor("meter_low"))
        grad.setColorAt(0.75, tm.qcolor("meter_mid"))
        grad.setColorAt(1.0, tm.qcolor("meter_high"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        for i in range(n):
            frac = (min(TOP_DB, max(FLOOR_DB, self.levels[i])) - FLOOR_DB) / (TOP_DB - FLOOR_DB)
            h = frac * r.height()
            p.drawRect(QRectF(r.left() + i * bw + 1, r.bottom() - h, max(1.0, bw - 2), h))
        p.setPen(QPen(tm.qcolor("meter_peak"), 1.5))
        for i in range(n):
            frac = (min(TOP_DB, max(FLOOR_DB, self.peaks[i])) - FLOOR_DB) / (TOP_DB - FLOOR_DB)
            if frac <= 0:
                continue
            y = r.bottom() - frac * r.height()
            p.drawLine(QPointF(r.left() + i * bw + 1, y), QPointF(r.left() + (i + 1) * bw - 1, y))
        if not self.caption and float(np.max(self.levels)) <= FLOOR_DB:
            p.setPen(tm.qcolor("text_muted"))
            p.setFont(tm.font(1.0))
            p.drawText(r, Qt.AlignCenter, "The spectrum of the audible version appears here, following the playback position")
        if self.caption:
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(QRectF(r.left(), r.top(), r.width() - 6, 16), Qt.AlignRight, self.caption)
        p.end()
