"""Whole-song dynamics timeline (loudness, RMS, crest, gain reduction).

Lanes share one time axis. Passages are shaded and can be clicked to select
them and seek the player. Values are the measured analysis series of the
original and of the selected master.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .theme_manager import theme_manager
from .waveform import _nice_step, format_time


@dataclass
class Lane:
    key: str
    title: str
    unit: str
    lo: float
    hi: float
    original: Optional[np.ndarray] = None
    master: Optional[np.ndarray] = None
    hop: float = 0.1
    master_hop: float = 0.1
    invert: bool = False   # gain reduction drawn downward from the top
    visible: bool = True


class DynamicsView(QWidget):
    passage_clicked = Signal(int)
    seek_requested = Signal(float)

    LANES = [("loudness", "Short-term loudness", "LUFS", -45.0, 0.0, False),
             ("rms", "RMS energy", "dBFS", -50.0, 0.0, False),
             ("crest", "Crest factor (1 s)", "dB", 0.0, 30.0, False),
             ("comp", "Compressor gain reduction", "dB", 0.0, 6.0, True),
             ("limiter", "Limiter gain reduction", "dB", 0.0, 8.0, True)]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(330)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.lanes = {k: Lane(k, t, u, lo, hi, invert=inv) for k, t, u, lo, hi, inv in self.LANES}
        self.duration = 0.0
        self.position = 0.0
        self.passages: list = []
        self.flagged: set[int] = set()
        self.selected: Optional[int] = None
        self.setMouseTracking(True)
        theme_manager().changed.connect(self.update)

    def set_data(self, duration: float, original_series=None, master_series=None,
                 comp_gr=None, limiter_gr=None, gr_hop: float = 0.01, passages=None, flagged=None) -> None:
        self.duration = duration
        self.passages = list(passages or [])
        self.flagged = set(flagged or [])
        for lane in self.lanes.values():
            lane.original = lane.master = None
        if original_series is not None:
            h = original_series.hop
            self.lanes["loudness"].original, self.lanes["loudness"].hop = original_series.short_term_lufs, h
            self.lanes["rms"].original, self.lanes["rms"].hop = original_series.rms_db, h
            self.lanes["crest"].original, self.lanes["crest"].hop = original_series.crest_db, h
        if master_series is not None:
            h = master_series.hop
            for key, arr in (("loudness", master_series.short_term_lufs), ("rms", master_series.rms_db),
                             ("crest", master_series.crest_db)):
                self.lanes[key].master, self.lanes[key].master_hop = arr, h
        for key, arr in (("comp", comp_gr), ("limiter", limiter_gr)):
            lane = self.lanes[key]
            lane.master = None if arr is None else np.asarray(arr)
            lane.master_hop = gr_hop
            if arr is not None and len(arr):
                lane.hi = max(3.0, float(np.ceil(np.max(arr) + 1.0)))
        self.update()

    def set_lane_visible(self, key: str, visible: bool) -> None:
        self.lanes[key].visible = visible
        self.update()

    def set_position(self, seconds: float) -> None:
        self.position = seconds
        self.update()

    def select_passage(self, index: Optional[int]) -> None:
        self.selected = index
        self.update()

    # ------------------------------------------------------------------ geometry
    def _visible(self) -> list[Lane]:
        return [l for l in self.lanes.values() if l.visible]

    def _area(self) -> QRectF:
        return QRectF(64, 24, max(20, self.width() - 76), max(20, self.height() - 46))

    def _lane_rects(self) -> list[tuple[Lane, QRectF]]:
        lanes = self._visible()
        area = self._area()
        if not lanes:
            return []
        gap = 8
        h = (area.height() - gap * (len(lanes) - 1)) / len(lanes)
        return [(l, QRectF(area.left(), area.top() + i * (h + gap), area.width(), h)) for i, l in enumerate(lanes)]

    def _tx(self, t: float) -> float:
        a = self._area()
        return a.left() + (t / self.duration if self.duration else 0.0) * a.width()

    def _xt(self, x: float) -> float:
        a = self._area()
        return float(np.clip((x - a.left()) / a.width(), 0, 1) * self.duration)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event):
        tm = theme_manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), tm.qcolor("panel_bg"))
        area = self._area()
        if self.duration <= 0:
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(self.rect(), Qt.AlignCenter, "Import and master a recording to see its dynamics over time")
            p.end()
            return
        # passages
        p.setFont(tm.font(0.8))
        for ps in self.passages:
            x0, x1 = self._tx(ps.start), self._tx(ps.end)
            if ps.index == self.selected:
                color = tm.qcolor("selection", 140)
            elif ps.index in self.flagged:
                color = tm.qcolor("status_flagged", 45)
            else:
                color = tm.qcolor("panel_alt_bg", 200 if ps.index % 2 else 90)
            p.fillRect(QRectF(x0, area.top() - 20, x1 - x0, area.height() + 20), color)
            p.setPen(tm.qcolor("text_muted"))
            text = ps.label() if hasattr(ps, "label") else ""
            metrics = p.fontMetrics()
            elided = metrics.elidedText(f"{ps.index + 1}. {text}", Qt.ElideRight, int(max(0, x1 - x0 - 6)))
            p.drawText(QPointF(x0 + 3, area.top() - 7), elided)
        for lane, rect in self._lane_rects():
            self._paint_lane(p, lane, rect)
        # time axis
        step = _nice_step(self.duration, area.width() / 90)
        t = 0.0
        p.setPen(tm.qcolor("text_muted"))
        while t <= self.duration + 1e-6:
            x = self._tx(t)
            p.drawText(QPointF(x - 10, area.bottom() + 16), format_time(t))
            t += step
        x = self._tx(self.position)
        p.setPen(QPen(tm.qcolor("cursor"), 1.6))
        p.drawLine(QPointF(x, area.top() - 20), QPointF(x, area.bottom()))
        p.end()

    def _paint_lane(self, p: QPainter, lane: Lane, rect: QRectF) -> None:
        tm = theme_manager()
        p.setPen(QPen(tm.qcolor("border"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(rect)
        p.setPen(tm.qcolor("text_muted"))
        p.setFont(tm.font(0.78))
        p.drawText(QRectF(2, rect.top(), 58, 14), Qt.AlignRight, f"{lane.hi:.0f}" if not lane.invert else "0")
        p.drawText(QRectF(2, rect.bottom() - 14, 58, 14), Qt.AlignRight,
                   f"{lane.lo:.0f}" if not lane.invert else f"-{lane.hi:.0f}")
        p.setFont(tm.font(0.85, bold=True))
        p.setPen(tm.qcolor("text"))
        p.drawText(QPointF(rect.left() + 6, rect.top() + 14), f"{lane.title} ({lane.unit})")
        if lane.original is not None:
            self._curve(p, lane, lane.original, lane.hop, rect, tm.series(2), 1.2)
        if lane.master is not None:
            self._curve(p, lane, lane.master, lane.master_hop, rect, tm.series(0), 1.6, fill=lane.invert)

    def _curve(self, p: QPainter, lane: Lane, data: np.ndarray, hop: float, rect: QRectF, color, width: float,
               fill: bool = False) -> None:
        data = np.asarray(data, dtype=float)
        if data.size < 2:
            return
        cols = max(2, int(rect.width()))
        idx = np.linspace(0, len(data), cols + 1).astype(int)
        idx[-1] = len(data)
        idx = np.minimum(idx, len(data) - 1)
        reduce = np.maximum if lane.invert else np.maximum
        vals = reduce.reduceat(data, idx[:-1]) if len(data) > cols else data
        times = (idx[:-1] if len(data) > cols else np.arange(len(data))) * hop
        span = lane.hi - lane.lo
        if lane.invert:
            ys = rect.top() + np.clip(vals / lane.hi, 0, 1) * rect.height()
        else:
            ys = rect.bottom() - np.clip((vals - lane.lo) / span, 0, 1) * rect.height()
        path = QPainterPath()
        for i, (t, y) in enumerate(zip(times, ys)):
            pt = QPointF(self._tx(t), y)
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        if fill:
            fill_path = QPainterPath(path)
            fill_path.lineTo(QPointF(self._tx(times[-1]), rect.top()))
            fill_path.lineTo(QPointF(self._tx(times[0]), rect.top()))
            fill_path.closeSubpath()
            c = color.__class__(color)
            c.setAlpha(70)
            p.fillPath(fill_path, c)
        p.setPen(QPen(color, width))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    # ------------------------------------------------------------------ interaction
    def mousePressEvent(self, event):
        if self.duration <= 0 or event.button() != Qt.LeftButton:
            return
        t = self._xt(event.position().x())
        for ps in self.passages:
            if ps.start <= t < ps.end:
                self.selected = ps.index
                self.passage_clicked.emit(ps.index)
                break
        self.seek_requested.emit(t)
        self.update()

    def mouseMoveEvent(self, event):
        if self.duration <= 0:
            return
        t = self._xt(event.position().x())
        lines = [format_time(t, True)]
        for lane in self._visible():
            for name, arr, hop in (("orig", lane.original, lane.hop), ("master", lane.master, lane.master_hop)):
                if arr is not None and len(arr):
                    i = min(len(arr) - 1, int(t / hop))
                    lines.append(f"{lane.title} [{name}]: {arr[i]:.1f} {lane.unit}")
        QToolTip.showText(event.globalPosition().toPoint(), "\n".join(lines), self)
