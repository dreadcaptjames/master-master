"""Appearance workspace: theme, colours, density, text scaling, contrast, animation."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QFrame, QGridLayout, QPushButton,
                               QRadioButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..context import AppContext
from ..widgets import ParameterSlider, group, hbox, label


class Swatch(QWidget):
    def __init__(self, colors: list[str], parent=None):
        super().__init__(parent)
        self.colors = colors
        self.setFixedSize(150, 26)

    def paintEvent(self, event):
        p = QPainter(self)
        w = self.width() / max(1, len(self.colors))
        for i, c in enumerate(self.colors):
            p.fillRect(int(i * w), 0, int(w) + 1, self.height(), QColor(c))
        p.end()


class ColorButton(QPushButton):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.value = ""
        self.setMinimumWidth(140)

    def set_value(self, value: str, fallback: str) -> None:
        self.value = value
        shown = value or fallback
        self.setText(f"{shown}  {'(custom)' if value else '(theme)'}")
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
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        outer.addLayout(grid)
        outer.addStretch(1)

        self.theme_group = QButtonGroup(self)
        theme_rows = []
        for name, theme in ctx.theme.available.items():
            radio = QRadioButton(name)
            radio.setChecked(name == ctx.prefs.theme)
            self.theme_group.addButton(radio)
            t = theme.tokens
            sw = Swatch([t["window_bg"], t["panel_bg"], t["accent"], t["waveform_left"], t["meter_mid"], t["text"]])
            theme_rows.append(hbox(radio, None, sw))
        self.theme_group.buttonToggled.connect(self._theme_toggled)
        grid.addWidget(group("Theme", *theme_rows), 0, 0)

        self.accent_btn = ColorButton("Accent")
        self.accent_reset = QPushButton("Reset")
        self.wave_btn = ColorButton("Waveform")
        self.wave_reset = QPushButton("Reset")
        self.meter_btn = ColorButton("Meter")
        self.meter_reset = QPushButton("Reset")
        grid.addWidget(group("Colours",
                             hbox(label("Accent colour"), None, self.accent_btn, self.accent_reset),
                             hbox(label("Waveform colour"), None, self.wave_btn, self.wave_reset),
                             hbox(label("Meter colour (low range)"), None, self.meter_btn, self.meter_reset)), 0, 1)

        self.density = QComboBox()
        self.density.addItem("Comfortable spacing", "comfortable")
        self.density.addItem("Compact spacing", "compact")
        self.density.setCurrentIndex(max(0, self.density.findData(ctx.prefs.density)))
        self.text_scale = ParameterSlider("Text size", 80, 150, 100, 5, "%", "Scales all interface text.", 0)
        self.text_scale.setValue(ctx.prefs.text_scale)
        self.contrast = QComboBox()
        self.contrast.addItem("Normal contrast", "normal")
        self.contrast.addItem("Increased contrast (brighter secondary text and borders)", "increased")
        self.contrast.setCurrentIndex(max(0, self.contrast.findData(ctx.prefs.contrast)))
        self.animations = QCheckBox("Animate meters (smoothing and peak-hold decay)")
        self.animations.setChecked(ctx.prefs.animations)
        grid.addWidget(group("Display", hbox(label("Density"), None, self.density), self.text_scale,
                             hbox(label("Contrast"), None, self.contrast), self.animations), 1, 0)
        grid.addWidget(group("About Appearance", label(
            "Changes apply immediately and are saved automatically. All themes style every part of the interface, "
            "including waveforms, meters, charts and processing-stage indicators.", "muted", wrap=True)), 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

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
        self._refresh_buttons()

    def _theme_toggled(self, button, checked: bool) -> None:
        if checked:
            self._set("theme", button.text())

    def _pick(self, pref: str, token: str) -> None:
        current = getattr(self.ctx.prefs, pref) or self.ctx.theme.theme.tokens[token]
        color = QColorDialog.getColor(QColor(current), self, "Choose colour")
        if color.isValid():
            self._set(pref, color.name())

    def _set(self, pref: str, value) -> None:
        setattr(self.ctx.prefs, pref, value)
        self.ctx.prefs.validate()
        self.ctx.theme.apply(self.ctx.prefs)
        self.ctx.save_prefs()
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        t = self.ctx.theme.theme.tokens
        p = self.ctx.prefs
        self.accent_btn.set_value(p.accent_color, t["accent"])
        self.wave_btn.set_value(p.waveform_color, t["waveform_left"])
        self.meter_btn.set_value(p.meter_color, t["meter_low"])
