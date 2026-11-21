"""Stereo waveform display with ruler, cursor, click/drag seeking.

Peak data is computed once per source (min/max per column at a fixed
resolution) and rendered into a cached pixmap that is rebuilt only when
the size, theme or source changes. The cursor is painted on top each frame.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme_manager import theme_manager

PEAK_COLUMNS = 6000
RULER_H = 22


def compute_peaks(audio: np.ndarray, columns: int = PEAK_COLUMNS) -> np.ndarray:
    """(columns, channels, 2) array of min/max values."""
    n = audio.shape[0]
    columns = max(1, min(columns, n))
    edges = np.linspace(0, n, columns + 1).astype(int)
    out = np.zeros((columns, audio.shape[1], 2), dtype=np.float32)
    starts = edges[:-1]
    # reduceat computes per-column min/max efficiently
    for ch in range(audio.shape[1]):
        data = audio[:, ch]
        out[:, ch, 0] = np.minimum.reduceat(data, starts)
        out[:, ch, 1] = np.maximum.reduceat(data, starts)
    return out


def format_time(seconds: float, precise: bool = False) -> str:
    seconds = max(0.0, seconds)
    m, s = divmod(seconds, 60.0)
    return f"{int(m)}:{s:04.1f}" if precise else f"{int(m)}:{int(s):02d}"


class WaveformView(QWidget):
    seek_requested = Signal(float)
    import_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._peaks: dict[str, np.ndarray] = {}
        self._active: Optional[str] = None
        self._overlay: Optional[str] = None
        self.duration = 0.0
        self.position = 0.0
        self.markers: list[tuple[float, str]] = []
        self._cache: Optional[QPixmap] = None
        self._cache_key = None
        self._dragging = False
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click or drag to move the playback position. Left/Right arrows move 5 seconds.")
        theme_manager().changed.connect(self._invalidate)

    # ---------------------------------------------------------------- data
    def set_source(self, key: str, audio: np.ndarray, sample_rate: int) -> None:
        self._peaks[key] = compute_peaks(np.asarray(audio))
        self.duration = audio.shape[0] / float(sample_rate)
        if self._active is None:
            self._active = key
        self._invalidate()

    def clear(self) -> None:
        self._peaks.clear()
        self._active = None
        self._overlay = None
        self.duration = 0.0
        self.position = 0.0
        self.markers = []
        self._invalidate()

    def remove_sources(self, keep: set[str]) -> None:
        for k in list(self._peaks):
            if k not in keep:
                del self._peaks[k]
        if self._active not in self._peaks:
            self._active = next(iter(self._peaks), None)
        self._invalidate()

    def show_source(self, key: str, overlay: Optional[str] = None) -> None:
        if key in self._peaks:
            self._active = key
        self._overlay = overlay if overlay in self._peaks and overlay != key else None
        self._invalidate()

    def set_markers(self, markers: list[tuple[float, str]]) -> None:
        self.markers = markers
        self._invalidate()

    def set_position(self, seconds: float) -> None:
        self.position = seconds
        self.update()

    def _invalidate(self) -> None:
        self._cache = None
        self.update()

    # ---------------------------------------------------------------- geometry
    def _plot_rect(self) -> QRectF:
        return QRectF(8, RULER_H, max(10, self.width() - 16), max(10, self.height() - RULER_H - 6))

    def _x_to_time(self, x: float) -> float:
        r = self._plot_rect()
        return float(np.clip((x - r.left()) / r.width(), 0, 1) * self.duration)

    def _time_to_x(self, t: float) -> float:
        r = self._plot_rect()
        return r.left() + (t / self.duration if self.duration else 0) * r.width()

    # ---------------------------------------------------------------- painting
    def _render_cache(self) -> QPixmap:
        tm = theme_manager()
        dpr = self.devicePixelRatioF()
        pix = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pix.setDevicePixelRatio(dpr)
        pix.fill(tm.qcolor("waveform_bg"))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self._plot_rect()
        # ruler
        p.setPen(tm.qcolor("text_muted"))
        p.setFont(tm.font(0.85))
        if self.duration > 0:
            step = _nice_step(self.duration, r.width() / 80)
            t = 0.0
            while t <= self.duration + 1e-6:
                x = self._time_to_x(t)
                p.setPen(tm.qcolor("waveform_grid"))
                p.drawLine(QPointF(x, RULER_H - 6), QPointF(x, r.bottom()))
                p.setPen(tm.qcolor("text_muted"))
                p.drawText(QPointF(x + 3, RULER_H - 8), format_time(t))
                t += step
        # channel lanes
        lane_h = r.height() / 2
        if not self._peaks:
            names_visible = False
        else:
            names_visible = True
        names = ["L", "R"]
        for ch in range(2):
            lane = QRectF(r.left(), r.top() + ch * lane_h, r.width(), lane_h)
            mid = lane.center().y()
            if not names_visible:
                continue
            p.setPen(QPen(tm.qcolor("waveform_grid"), 1))
            p.drawLine(QPointF(lane.left(), mid), QPointF(lane.right(), mid))
            if self._active in self._peaks:
                color = tm.qcolor("waveform_left" if ch == 0 else "waveform_right")
                self._draw_channel(p, self._peaks[self._active], ch, lane, color, filled=True)
            if self._overlay and self._overlay in self._peaks:
                # original drawn on top as an outline so level and dynamics changes stay visible
                self._draw_channel(p, self._peaks[self._overlay], ch, lane, tm.qcolor("text", 120), filled=False)
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(QPointF(lane.left() + 4, lane.top() + 14), names[ch])
        # track boundaries
        if self.duration > 0:
            pen = QPen(tm.qcolor("accent"), 1.5)
            p.setPen(pen)
            p.drawLine(QPointF(r.left(), r.top()), QPointF(r.left(), r.bottom()))
            p.drawLine(QPointF(r.right(), r.top()), QPointF(r.right(), r.bottom()))
        for t, text in self.markers:
            x = self._time_to_x(t)
            p.setPen(QPen(tm.qcolor("border_strong"), 1, Qt.DashLine))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.setPen(QPen(tm.qcolor("border"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)
        if not self._peaks:
            zone = r.adjusted(24, 18, -24, -18)
            p.setPen(QPen(tm.qcolor("border_strong"), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(zone, 12, 12)
            p.setPen(tm.qcolor("text"))
            p.setFont(tm.font(1.35, bold=True))
            p.drawText(zone.adjusted(0, 0, 0, -26), Qt.AlignCenter, "Drop a finished mix here")
            p.setPen(tm.qcolor("text_muted"))
            p.setFont(tm.font(1.0))
            p.drawText(zone.adjusted(0, 30, 0, 0), Qt.AlignCenter,
                       "or click to browse  ·  WAV, AIFF, FLAC (MP3/M4A with FFmpeg)  ·  the original is never modified")
        p.end()
        return pix

    def _draw_channel(self, p: QPainter, peaks: np.ndarray, ch: int, lane: QRectF, color, filled: bool) -> None:
        width = max(2, int(lane.width()))
        cols = peaks.shape[0]
        idx = np.linspace(0, cols, width + 1).astype(int)
        idx[-1] = cols
        mins = np.minimum.reduceat(peaks[:, ch, 0], idx[:-1])
        maxs = np.maximum.reduceat(peaks[:, ch, 1], idx[:-1])
        xs = lane.left() + np.arange(width) * lane.width() / width
        half = lane.height() / 2 * 0.95
        mid = lane.center().y()
        top = [QPointF(x, mid - mx * half) for x, mx in zip(xs, maxs)]
        bottom = [QPointF(x, mid - mn * half) for x, mn in zip(xs[::-1], mins[::-1])]
        poly = QPolygonF(top + bottom)
        path = QPainterPath()
        path.addPolygon(poly)
        if filled:
            p.setPen(QPen(color, 0.8))
            p.setBrush(color)
        else:
            p.setPen(QPen(color, 1))
            p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def paintEvent(self, event):
        key = (self.width(), self.height(), self._active, self._overlay, self.devicePixelRatioF())
        if self._cache is None or self._cache_key != key:
            self._cache = self._render_cache()
            self._cache_key = key
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache)
        if self.duration > 0:
            tm = theme_manager()
            r = self._plot_rect()
            x = self._time_to_x(self.position)
            p.setPen(QPen(tm.qcolor("cursor"), 2))
            p.drawLine(QPointF(x, RULER_H - 4), QPointF(x, r.bottom()))
            p.setFont(tm.font(0.85, bold=True))
            p.drawText(QPointF(min(x + 4, r.right() - 50), r.bottom() - 4), format_time(self.position, True))
        p.end()

    def resizeEvent(self, event):
        self._cache = None
        super().resizeEvent(event)

    # ---------------------------------------------------------------- mouse
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self._peaks:
            self.import_requested.emit()
            return
        if event.button() == Qt.LeftButton and self.duration > 0:
            self._dragging = True
            self.position = self._x_to_time(event.position().x())
            self.seek_requested.emit(self.position)
            self.update()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.position = self._x_to_time(event.position().x())
            self.seek_requested.emit(self.position)
            self.update()

    def mouseReleaseEvent(self, event):
        self._dragging = False


def _nice_step(duration: float, max_ticks: float) -> float:
    for step in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200):
        if duration / step <= max(1.0, max_ticks):
            return float(step)
    return 1800.0
