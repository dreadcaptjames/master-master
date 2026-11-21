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


# --------------------------------------------------------------------------- feedback widgets


class Toast(QFrame):
    """Transient notification shown in the bottom-right corner of the window."""

    def __init__(self, parent: QWidget):
        from PySide6.QtCore import QTimer

        super().__init__(parent)
        self.setProperty("role", "toast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(10)
        self.icon = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(380)
        self.close_btn = QToolButton()
        self.close_btn.setText("✕")
        self.close_btn.setAutoRaise(True)
        self.close_btn.clicked.connect(self.hide)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.close_btn, 0, Qt.AlignTop)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, message: str, level: str = "info", seconds: float = 5.0) -> None:
        from .icons import severity_icon

        self.icon.setPixmap(severity_icon(level).pixmap(16, 16))
        self.text.setText(message)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(int(seconds * 1000))

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        margin = 22
        self.move(parent.width() - self.width() - margin, parent.height() - self.height() - margin - 24)


class EmptyState(QFrame):
    """Friendly placeholder explaining what to do before a workspace has data."""

    def __init__(self, title: str, message: str, action_text: str = "", parent=None):
        from PySide6.QtWidgets import QPushButton

        super().__init__(parent)
        self.setProperty("role", "empty")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 40, 40, 40)
        lay.setSpacing(12)
        lay.addStretch(1)
        self.title = QLabel(title)
        self.title.setProperty("role", "empty-title")
        self.title.setAlignment(Qt.AlignCenter)
        self.message = QLabel(message)
        self.message.setProperty("role", "muted")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setFixedWidth(540)
        self.message.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.MinimumExpanding)
        lay.addWidget(self.title)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.message)
        row.addStretch(1)
        lay.addLayout(row)
        self.action = QPushButton(action_text)
        self.action.setProperty("role", "primary")
        self.action.setVisible(bool(action_text))
        lay.addWidget(self.action, 0, Qt.AlignHCenter)
        lay.addStretch(2)

    def set_text(self, title: str, message: str, action_text: Optional[str] = None) -> None:
        self.title.setText(title)
        self.message.setText(message)
        if action_text is not None:
            self.action.setText(action_text)
            self.action.setVisible(bool(action_text))


class ContentOrEmpty(QWidget):
    """Shows either an :class:`EmptyState` or the real content widget."""

    def __init__(self, content: QWidget, empty: EmptyState, parent=None):
        from PySide6.QtWidgets import QStackedLayout

        super().__init__(parent)
        self._stack = QStackedLayout(self)
        self._stack.addWidget(empty)
        self._stack.addWidget(content)
        self.empty, self.content = empty, content

    def set_empty(self, empty: bool) -> None:
        self._stack.setCurrentWidget(self.empty if empty else self.content)

    @property
    def is_empty(self) -> bool:
        return self._stack.currentWidget() is self.empty


SHORTCUTS = [
    ("Space", "Play / pause"),
    ("Left / Right", "Move playback 5 seconds back / forward"),
    ("Home", "Return to the start"),
    ("A", "Switch between original and master (A/B)"),
    ("Ctrl+O", "Import a mix"),
    ("Ctrl+Shift+O", "Import a reference track"),
    ("Ctrl+Return", "Start mastering"),
    ("Esc", "Cancel the running job"),
    ("Ctrl+E", "Go to Export"),
    ("Ctrl+1 … Ctrl+6", "Switch workspace"),
    ("F1", "Show this list"),
]


def show_shortcuts(parent: QWidget) -> None:
    from PySide6.QtWidgets import QDialog, QDialogButtonBox

    dlg = QDialog(parent)
    dlg.setWindowTitle("Keyboard Shortcuts")
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(20, 18, 20, 14)
    grid = QGridLayout()
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(8)
    for row, (keys, what) in enumerate(SHORTCUTS):
        k = QLabel(keys)
        k.setProperty("role", "kbd")
        grid.addWidget(k, row, 0, Qt.AlignLeft)
        grid.addWidget(QLabel(what), row, 1)
    lay.addLayout(grid)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(dlg.reject)
    lay.addWidget(buttons)
    dlg.exec()


def signed(value) -> str:
    """Format a change with an explicit sign."""
    if value is None:
        return "-"
    return f"{value:+.2f}"


PARAMETER_NAMES = {
    "target_lufs": "Target loudness", "true_peak_ceiling": "True-peak ceiling", "max_limiter_gr": "Maximum limiting",
    "compression_strength": "Compression strength", "reference_influence": "Reference EQ influence",
    "tonal_character": "Tonal character", "tonal_correction_scale": "Tonal EQ amount",
    "ceiling_margin_db": "Internal ceiling margin", "lf_stereo": "LF stereo stabilization",
}


def humanize_key(key: str) -> str:
    """Readable label for measurement/parameter keys such as ``dc_offset_dbfs``."""
    units = {"dbfs": "dBFS", "dbtp": "dBTP", "db": "dB", "lufs": "LUFS", "lu": "LU", "hz": "Hz", "ms": "ms",
             "pct": "%", "s": "s"}
    words = {"gr": "gain reduction", "lf": "LF", "hf": "HF", "plr": "PLR", "p99.5": "99.5th pct", "lra": "LRA",
             "dc": "DC", "eq": "EQ", "tp": "true peak"}
    if key in PARAMETER_NAMES:
        return PARAMETER_NAMES[key]
    parts = str(key).split("_")
    unit = ""
    if len(parts) > 1 and parts[-1].lower() in units:
        unit = units[parts[-1].lower()]
        parts = parts[:-1]
    text = " ".join(words.get(p.lower(), p) for p in parts).strip()
    text = text[:1].upper() + text[1:] if text else str(key)
    return f"{text} ({unit})" if unit else text
