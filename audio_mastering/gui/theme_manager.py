"""Application-wide theme state; switching is immediate (no restart)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from .. import themes
from ..settings import Preferences


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.available = themes.available_themes()
        if not self.available:
            raise RuntimeError("No themes found in assets/themes.")
        self.theme: themes.Theme = self.available.get(themes.DEFAULT_THEME) or next(iter(self.available.values()))
        self.text_scale = 100.0
        self.density = "comfortable"
        self.animations = True

    def apply(self, prefs: Preferences, app: Optional[QApplication] = None) -> None:
        base = self.available.get(prefs.theme) or self.available.get(themes.DEFAULT_THEME) or next(iter(self.available.values()))
        accent = prefs.accent_color if themes.is_valid_color(prefs.accent_color or "") else ""
        wave = prefs.waveform_color if themes.is_valid_color(prefs.waveform_color or "") else ""
        meter = prefs.meter_color if themes.is_valid_color(prefs.meter_color or "") else ""
        self.theme = base.with_overrides(accent, wave, meter, prefs.contrast)
        self.text_scale = prefs.text_scale
        self.density = prefs.density
        self.animations = prefs.animations
        app = app or QApplication.instance()
        if app is not None:
            try:
                icons = themes.write_indicator_icons(self.theme)
            except OSError:
                icons = None
            app.setStyleSheet(themes.build_stylesheet(self.theme, self.text_scale, self.density, icons))
            app.setPalette(self.palette())
            font = app.font()
            font.setPointSizeF(10.0 * self.text_scale / 100.0)
            app.setFont(font)
        self.changed.emit()

    def palette(self) -> QPalette:
        c = self.qcolor
        pal = QPalette()
        pal.setColor(QPalette.Window, c("window_bg"))
        pal.setColor(QPalette.WindowText, c("text"))
        pal.setColor(QPalette.Base, c("input_bg"))
        pal.setColor(QPalette.AlternateBase, c("panel_alt_bg"))
        pal.setColor(QPalette.Text, c("text"))
        pal.setColor(QPalette.Button, c("button_bg"))
        pal.setColor(QPalette.ButtonText, c("button_text"))
        pal.setColor(QPalette.Highlight, c("selection"))
        pal.setColor(QPalette.HighlightedText, c("text"))
        pal.setColor(QPalette.ToolTipBase, c("tooltip_bg"))
        pal.setColor(QPalette.ToolTipText, c("tooltip_text"))
        pal.setColor(QPalette.PlaceholderText, c("text_muted"))
        return pal

    def qcolor(self, key: str, alpha: Optional[int] = None) -> QColor:
        col = QColor(self.theme.color(key))
        if alpha is not None:
            col.setAlpha(alpha)
        return col

    def series(self, index: int) -> QColor:
        return QColor(self.theme.series(index))

    def font(self, scale: float = 1.0, bold: bool = False) -> QFont:
        f = QFont(QApplication.font())
        f.setPointSizeF(max(6.0, 9.0 * self.text_scale / 100.0 * scale))
        f.setBold(bold)
        return f


_manager: Optional[ThemeManager] = None


def theme_manager() -> ThemeManager:
    global _manager
    if _manager is None:
        _manager = ThemeManager()
    return _manager
