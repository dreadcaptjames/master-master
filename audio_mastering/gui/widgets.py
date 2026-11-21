"""Reusable controls: labelled parameter sliders, status pills, tables."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QSizePolicy, QSlider, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from .theme_manager import theme_manager


class TickSlider(QSlider):
    """Horizontal slider that draws a marker at its neutral/default position."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.neutral: Optional[int] = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.neutral is None or self.maximum() == self.minimum():
            return
        p = QPainter(self)
        frac = (self.neutral - self.minimum()) / (self.maximum() - self.minimum())
        handle = 16
        x = int(handle / 2 + frac * (self.width() - handle))
        pen = QPen(theme_manager().qcolor("text_muted"))
        pen.setWidth(2)
        p.setPen(pen)
        p.drawLine(x, 1, x, 5)
        p.drawLine(x, self.height() - 5, x, self.height() - 1)
        p.end()


class ParameterSlider(QWidget):
    """A slider for one numeric mastering parameter.

    Shows a descriptive label, the current value with units, the minimum and
    maximum, a neutral/default marker, a tooltip and a reset button.
    """

    valueChanged = Signal(float)

    def __init__(self, label: str, minimum: float, maximum: float, default: float, step: float, unit: str = "",
                 tooltip: str = "", decimals: int = 1, formatter: Optional[Callable[[float], str]] = None,
                 min_label: Optional[str] = None, max_label: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.minimum, self.maximum, self.default, self.step = minimum, maximum, default, step
        self.unit, self.decimals, self.formatter = unit, decimals, formatter
        self._steps = int(round((maximum - minimum) / step))
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 2, 0, 6)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(2)
        self.name_label = QLabel(label)
        self.value_label = QLabel()
        self.value_label.setProperty("role", "value")
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.reset_button = QToolButton()
        self.reset_button.setText("↺")
        self.reset_button.setProperty("role", "reset")
        self.reset_button.setToolTip(f"Reset to default ({self._fmt(default)})")
        self.reset_button.setCursor(Qt.PointingHandCursor)
        self.reset_button.clicked.connect(self.reset)
        self.slider = TickSlider()
        self.slider.setRange(0, self._steps)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(max(1, self._steps // 10))
        self.slider.neutral = self._to_pos(default)
        self.slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.min_label = QLabel(min_label or self._fmt(minimum))
        self.max_label = QLabel(max_label or self._fmt(maximum))
        for lab in (self.min_label, self.max_label):
            lab.setProperty("role", "muted")
        self.max_label.setAlignment(Qt.AlignRight)
        layout.addWidget(self.name_label, 0, 0)
        layout.addWidget(self.value_label, 0, 1)
        layout.addWidget(self.reset_button, 0, 2)
        layout.addWidget(self.slider, 1, 0, 1, 3)
        layout.addWidget(self.min_label, 2, 0)
        layout.addWidget(self.max_label, 2, 1, 1, 2)
        layout.setColumnStretch(0, 1)
        tip = tooltip + f"\n\nRange {self._fmt(minimum)} to {self._fmt(maximum)}; default {self._fmt(default)}." \
                        "\nDouble-click the slider or press ↺ to reset."
        for w in (self, self.slider, self.name_label, self.value_label):
            w.setToolTip(tip.strip())
        self.slider.valueChanged.connect(self._on_slider)
        self.slider.mouseDoubleClickEvent = lambda e: self.reset()
        self.setValue(default)

    def _to_pos(self, value: float) -> int:
        return int(round((min(self.maximum, max(self.minimum, value)) - self.minimum) / self.step))

    def _fmt(self, value: float) -> str:
        if self.formatter:
            return self.formatter(value)
        text = f"{value:.{self.decimals}f}"
        return f"{text} {self.unit}".strip()

    def value(self) -> float:
        return round(self.minimum + self.slider.value() * self.step, 6)

    def setValue(self, value: float) -> None:
        self.slider.setValue(self._to_pos(value))
        self._update_label()

    def reset(self) -> None:
        self.setValue(self.default)

    def _on_slider(self, _pos: int) -> None:
        self._update_label()
        self.valueChanged.emit(self.value())

    def _update_label(self) -> None:
        self.value_label.setText(self._fmt(self.value()))
        self.reset_button.setEnabled(abs(self.value() - self.default) > 1e-9)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 - Qt naming
        super().setEnabled(enabled)


STATUS_LABELS = {"applied": "Applied", "bypassed": "Bypassed", "partial": "Partially applied",
                 "flagged": "Flagged for review", "failed": "Failed", "pending": "Not run yet"}


def status_color(status: str) -> QColor:
    key = {"applied": "status_applied", "bypassed": "status_bypassed", "partial": "status_partial",
           "flagged": "status_flagged", "failed": "status_failed", "pass": "status_applied",
           "warn": "status_flagged", "fail": "status_failed"}.get(status, "status_pending")
    return theme_manager().qcolor(key)


class StatusDot(QWidget):
    def __init__(self, status: str = "pending", parent=None):
        super().__init__(parent)
        self.status = status
        self.setFixedSize(12, 12)
        theme_manager().changed.connect(self.update)

    def set_status(self, status: str) -> None:
        self.status = status
        self.setToolTip(STATUS_LABELS.get(status, status))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(status_color(self.status))
        p.drawEllipse(1, 1, 10, 10)
        p.end()


def group(title: str, *widgets, spacing: int = 8) -> QGroupBox:
    box = QGroupBox(title)
    lay = QVBoxLayout(box)
    lay.setSpacing(spacing)
    for w in widgets:
        if isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return box


def label(text: str = "", role: Optional[str] = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    if wrap:
        lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
    return lab


def hbox(*widgets, spacing: int = 8, stretch_last: bool = False) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    if stretch_last:
        lay.addStretch(1)
    return lay


class DataTable(QTableWidget):
    """Read-only table with sensible defaults."""

    def __init__(self, headers: list[str], parent=None, stretch_column: int = -1):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setShowGrid(False)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setStretchLastSection(stretch_column == -1)
        if stretch_column >= 0:
            header.setSectionResizeMode(stretch_column, QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(26)

    def set_rows(self, rows: list[list], tooltips: Optional[list[str]] = None,
                 colors: Optional[list[Optional[QColor]]] = None) -> None:
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(format_value(value))
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if tooltips and r < len(tooltips) and tooltips[r]:
                    item.setToolTip(tooltips[r])
                if colors and r < len(colors) and colors[r] is not None and c == 0:
                    item.setForeground(colors[r])
                self.setItem(r, c, item)


def format_value(value, digits: int = 2) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    if isinstance(value, (list, tuple)):
        return ", ".join(format_value(v) for v in value)
    return str(value)


class Separator(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.HLine)
        self.setFixedHeight(1)
