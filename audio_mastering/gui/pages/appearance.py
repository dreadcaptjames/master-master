"""Appearance workspace: theme, colours, density, text scaling, contrast, animation."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFrame, QGridLayout, QHBoxLayout, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..context import AppContext
from ..widgets import ParameterSlider, group, hbox, label


class ThemePreview(QWidget):
    """Miniature mock-up of the interface in a theme's colours."""

    def __init__(self, tokens: dict, parent=None):
        super().__init__(parent)
        self.t = tokens
        self.setMinimumSize(200, 112)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        t = self.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["window_bg"]))
        p.drawRoundedRect(QRectF(0, 0, w, h), 8, 8)
        p.setBrush(QColor(t["sidebar_bg"]))
        p.drawRoundedRect(QRectF(0, 0, w * 0.2, h), 8, 8)
        p.setBrush(QColor(t["accent"]))
        p.drawRoundedRect(QRectF(w * 0.03, h * 0.18, w * 0.14, h * 0.09), 2, 2)
        for i in range(3):
            p.setBrush(QColor(t["text_muted"]))
            p.drawRoundedRect(QRectF(w * 0.03, h * (0.34 + i * 0.13), w * 0.11, h * 0.05), 2, 2)
        panel = QRectF(w * 0.24, h * 0.1, w * 0.72, h * 0.5)
        p.setBrush(QColor(t["waveform_bg"]))
        p.setPen(QPen(QColor(t["border"]), 1))
        p.drawRoundedRect(panel, 4, 4)
        p.setPen(QPen(QColor(t["waveform_left"]), 1.4))
        import math

        mid = panel.center().y()
        for i in range(60):
            x = panel.left() + 4 + i * (panel.width() - 8) / 60
            amp = (0.35 + 0.6 * abs(math.sin(i * 0.37))) * panel.height() * 0.4
            p.drawLine(x, mid - amp, x, mid + amp)
        p.setPen(Qt.NoPen)
        for i, key in enumerate(("meter_low", "meter_low", "meter_mid", "meter_low", "meter_high")):
            p.setBrush(QColor(t[key]))
            bh = h * (0.1 + 0.05 * ((i * 3) % 4))
            p.drawRect(QRectF(w * 0.26 + i * w * 0.05, h * 0.92 - bh, w * 0.035, bh))
        p.setBrush(QColor(t["panel_bg"]))
        p.setPen(QPen(QColor(t["border"]), 1))
        p.drawRoundedRect(QRectF(w * 0.56, h * 0.68, w * 0.4, h * 0.24), 4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["accent"]))
        p.drawRoundedRect(QRectF(w * 0.6, h * 0.74, w * 0.14, h * 0.12), 3, 3)
        p.setBrush(QColor(t["text"]))
        p.drawRoundedRect(QRectF(w * 0.78, h * 0.77, w * 0.14, h * 0.05), 2, 2)
        p.end()


class ThemeCard(QFrame):
    clicked = Signal(str)

    def __init__(self, name: str, tokens: dict, parent=None):
        super().__init__(parent)
        self.name = name
        self.setProperty("role", "card")
        self.setProperty("selected", "false")
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        lay.addWidget(ThemePreview(tokens))
        self.title = label(name, "heading")
        lay.addWidget(self.title)
        self.setToolTip(f"Switch to the {name} theme")

    def set_selected(self, selected: bool) -> None:
        value = "true" if selected else "false"
        if self.property("selected") != value:
            self.setProperty("selected", value)
            self.style().unpolish(self)
            self.style().polish(self)
        self.title.setText(("✓  " if selected else "") + self.name)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.name)


class ColorButton(QPushButton):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.value = ""
        self.setMinimumWidth(150)
        self.setCursor(Qt.PointingHandCursor)

    def set_value(self, value: str, fallback: str) -> None:
        self.value = value
        shown = value or fallback
        self.setText(f"{shown}  {'· custom' if value else '· theme'}")
        self.setStyleSheet(f"QPushButton {{ border-left: 18px solid {shown}; }}")


class AppearancePage(QWidget):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(14)

        self.cards: dict[str, ThemeCard] = {}
        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        for name, theme in ctx.theme.available.items():
            card = ThemeCard(name, theme.tokens)
            card.clicked.connect(lambda n: self._set("theme", n))
            self.cards[name] = card
            cards_row.addWidget(card)
        outer.addWidget(group("Theme", cards_row, label(
            "Themes restyle every part of the interface immediately: panels, controls, waveforms, meters, charts and "
            "processing-stage indicators. Your choice is saved automatically.", "muted", wrap=True)))

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        self.accent_btn = ColorButton("Accent")
        self.accent_reset = QPushButton("Use theme")
        self.wave_btn = ColorButton("Waveform")
        self.wave_reset = QPushButton("Use theme")
        self.meter_btn = ColorButton("Meter")
        self.meter_reset = QPushButton("Use theme")
        grid.addWidget(group("Colours",
                             hbox(label("Accent (buttons, sliders, highlights)"), None, self.accent_btn, self.accent_reset),
                             hbox(label("Waveform"), None, self.wave_btn, self.wave_reset),
                             hbox(label("Meters (low range)"), None, self.meter_btn, self.meter_reset)), 0, 1)

        self.density = QComboBox()
        self.density.addItem("Comfortable spacing", "comfortable")
        self.density.addItem("Compact spacing", "compact")
        self.text_scale = ParameterSlider("Text size", 80, 150, 100, 5, "%", "Scales all interface text.", 0)
        self.contrast = QComboBox()
        self.contrast.addItem("Normal contrast", "normal")
        self.contrast.addItem("Increased contrast", "increased")
        self.contrast.setToolTip("Increased contrast brightens secondary text and borders.")
        self.animations = QCheckBox("Animate meters (smoothing and peak-hold decay)")
        grid.addWidget(group("Display", hbox(label("Density"), None, self.density), self.text_scale,
                             hbox(label("Contrast"), None, self.contrast), self.animations), 0, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        outer.addLayout(grid)
        outer.addStretch(1)

        self.accent_btn.clicked.connect(lambda: self._pick("accent_color", "accent"))
        self.wave_btn.clicked.connect(lambda: self._pick("waveform_color", "waveform_left"))
        self.meter_btn.clicked.connect(lambda: self._pick("meter_color", "meter_low"))
        self.accent_reset.clicked.connect(lambda: self._set("accent_color", ""))
        self.wave_reset.clicked.connect(lambda: self._set("waveform_color", ""))
        self.meter_reset.clicked.connect(lambda: self._set("meter_color", ""))
        self.density.activated.connect(lambda _i: self._set("density", self.density.currentData()))
        self.contrast.activated.connect(lambda _i: self._set("contrast", self.contrast.currentData()))
        self.text_scale.valueChanged.connect(lambda v: self._set("text_scale", v))
        self.animations.toggled.connect(lambda on: self._set("animations", on))
        ctx.theme.changed.connect(self.sync)
        self.sync()

    def _pick(self, pref: str, token: str) -> None:
        current = getattr(self.ctx.prefs, pref) or self.ctx.theme.theme.tokens[token]
        color = QColorDialog.getColor(QColor(current), self, "Choose colour")
        if color.isValid():
            self._set(pref, color.name())

    def _set(self, pref: str, value) -> None:
        if getattr(self.ctx.prefs, pref) == value:
            return
        setattr(self.ctx.prefs, pref, value)
        self.ctx.prefs.validate()
        self.ctx.theme.apply(self.ctx.prefs)
        self.ctx.save_prefs()

    def sync(self) -> None:
        """Reflect the active preferences in every control (also after external changes)."""
        p = self.ctx.prefs
        current = self.ctx.theme.theme.name
        for name, card in self.cards.items():
            card.set_selected(name == current)
        t = self.ctx.theme.theme.tokens
        self.accent_btn.set_value(p.accent_color, t["accent"])
        self.wave_btn.set_value(p.waveform_color, t["waveform_left"])
        self.meter_btn.set_value(p.meter_color, t["meter_low"])
        self.accent_reset.setEnabled(bool(p.accent_color))
        self.wave_reset.setEnabled(bool(p.waveform_color))
        self.meter_reset.setEnabled(bool(p.meter_color))
        for combo, value in ((self.density, p.density), (self.contrast, p.contrast)):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self.text_scale.blockSignals(True)
        self.text_scale.setValue(p.text_scale)
        self.text_scale.blockSignals(False)
        self.text_scale.slider.blockSignals(False)
        self.animations.blockSignals(True)
        self.animations.setChecked(p.animations)
        self.animations.blockSignals(False)
