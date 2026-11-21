"""Centralised theme tokens (JSON) and Qt stylesheet generation.

Themes live in ``assets/themes/*.json``. Each defines the same set of colour
tokens; custom widgets read tokens from the active :class:`Theme`, and Qt
widgets are styled by the stylesheet built in :func:`build_stylesheet`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import paths

REQUIRED_TOKENS = [
    "window_bg", "panel_bg", "panel_alt_bg", "sidebar_bg", "input_bg", "border", "border_strong", "text",
    "text_muted", "text_inverse", "accent", "accent_hover", "accent_text", "button_bg", "button_hover",
    "button_pressed", "button_text", "slider_groove", "slider_fill", "slider_handle", "waveform_bg",
    "waveform_left", "waveform_right", "waveform_grid", "cursor", "meter_low", "meter_mid", "meter_high",
    "meter_peak", "chart_grid", "chart_series", "status_applied", "status_bypassed", "status_partial",
    "status_flagged", "status_failed", "status_pending", "success", "warning", "danger", "selection",
    "tooltip_bg", "tooltip_text", "scrollbar",
]

DEFAULT_THEME = "Dark Navy"


@dataclass
class Theme:
    name: str
    dark: bool
    tokens: dict
    file: Optional[Path] = None
    overrides: dict = field(default_factory=dict)

    def color(self, key: str) -> str:
        return self.overrides.get(key) or self.tokens[key]

    def series(self, index: int) -> str:
        values = self.tokens["chart_series"]
        return values[index % len(values)]

    def with_overrides(self, accent: str = "", waveform: str = "", meter: str = "",
                       contrast: str = "normal") -> "Theme":
        ov = {}
        if accent:
            ov.update({"accent": accent, "accent_hover": _lighten(accent, 0.12), "slider_fill": accent,
                       "accent_text": _readable_on(accent)})
        if waveform:
            ov.update({"waveform_left": waveform, "waveform_right": _lighten(waveform, -0.18)})
        if meter:
            ov.update({"meter_low": meter})
        if contrast == "increased":
            ov.setdefault("text_muted", self.tokens["text"])
            ov.setdefault("border", self.tokens["border_strong"])
        return Theme(self.name, self.dark, self.tokens, self.file, ov)


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _lighten(value: str, amount: float) -> str:
    r, g, b = _hex_to_rgb(value)
    if amount >= 0:
        r, g, b = (int(c + (255 - c) * amount) for c in (r, g, b))
    else:
        r, g, b = (int(c * (1 + amount)) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _readable_on(value: str) -> str:
    r, g, b = _hex_to_rgb(value)
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#000000" if luminance > 140 else "#ffffff"


def is_valid_color(value: str) -> bool:
    try:
        return value.startswith("#") and len(value) == 7 and bool(_hex_to_rgb(value))
    except ValueError:
        return False


def load_theme_file(path: Path) -> Theme:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [k for k in REQUIRED_TOKENS if k not in data.get("tokens", {})]
    if missing:
        raise ValueError(f"Theme {path.name} is missing tokens: {', '.join(missing)}")
    return Theme(data["name"], bool(data.get("dark", True)), data["tokens"], Path(path))


def available_themes(directory: Optional[Path] = None) -> dict[str, Theme]:
    directory = directory or paths.themes_dir()
    themes = {}
    order = ["Dark Navy", "Graphite", "Dark Red", "Light", "High Contrast"]
    for file in sorted(Path(directory).glob("*.json")):
        try:
            t = load_theme_file(file)
            themes[t.name] = t
        except (OSError, ValueError, KeyError):
            continue
    return dict(sorted(themes.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))


def write_indicator_icons(theme: Theme, directory: Optional[Path] = None) -> Path:
    """Write small SVG indicators (check mark, arrows, radio dot) coloured for ``theme``.

    Qt stylesheets reference images by file, so the icons are cached per colour set
    in the private workspace.
    """
    import hashlib

    c = theme.color
    colours = (c("accent_text"), c("text_muted"), c("text"))
    key = hashlib.sha1("|".join(colours).encode("utf-8")).hexdigest()[:10]
    base = (directory or (paths.data_dir() / "ui-cache")) / key
    base.mkdir(parents=True, exist_ok=True)
    on_accent, muted, text = colours
    svgs = {
        "check.svg": f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.2 8.4l3 3 6.6-7" '
                     f'fill="none" stroke="{on_accent}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "dot.svg": f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="3.6" fill="{on_accent}"/></svg>',
        "down.svg": f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12"><path d="M2.5 4.5l3.5 3.5 3.5-3.5" '
                    f'fill="none" stroke="{muted}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "right.svg": f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12"><path d="M4.5 2.5l3.5 3.5-3.5 3.5" '
                     f'fill="none" stroke="{muted}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "down_text.svg": f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12"><path d="M2.5 4.5l3.5 3.5 3.5-3.5" '
                         f'fill="none" stroke="{text}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    }
    for name, content in svgs.items():
        target = base / name
        if not target.exists():
            target.write_text(content, encoding="utf-8")
    return base


def build_stylesheet(theme: Theme, text_scale: float = 100.0, density: str = "comfortable",
                     icons: Optional[Path] = None) -> str:
    """Qt stylesheet for every standard widget, derived from theme tokens."""
    c = theme.color
    base = 10.0 * text_scale / 100.0
    pad = 6 if density == "compact" else 9
    gap = 4 if density == "compact" else 7
    radius = 6
    hc = theme.name == "High Contrast"
    bw = 2 if hc else 1
    icon_rules = ""
    if icons is not None:
        u = Path(icons).as_posix()
        icon_rules = f"""
QCheckBox::indicator:checked {{{{ image: url({u}/check.svg); }}}}
QRadioButton::indicator:checked {{{{ image: url({u}/dot.svg); }}}}
QComboBox::down-arrow {{{{ image: url({u}/down.svg); width: 11px; height: 11px; }}}}
QComboBox::down-arrow:on {{{{ image: url({u}/down_text.svg); }}}}
QTreeView::branch:has-children:!has-siblings:closed, QTreeView::branch:closed:has-children:has-siblings {{{{
    image: url({u}/right.svg); }}}}
QTreeView::branch:open:has-children:!has-siblings, QTreeView::branch:open:has-children:has-siblings {{{{
    image: url({u}/down.svg); }}}}
"""
        icon_rules = icon_rules.replace("{{", "{").replace("}}", "}")
    return f"""
* {{ font-size: {base:.1f}pt; }}
QWidget {{ color: {c('text')}; selection-background-color: {c('selection')}; selection-color: {c('text')}; }}
QMainWindow, QDialog, QMessageBox, QColorDialog, QFileDialog, QStackedWidget {{ background-color: {c('window_bg')}; }}
QLabel {{ background: transparent; }}
QLabel[role="title"] {{ font-size: {base * 1.55:.1f}pt; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: {base * 1.15:.1f}pt; font-weight: 600; }}
QLabel[role="muted"] {{ color: {c('text_muted')}; }}
QLabel[role="value"] {{ font-weight: 600; color: {c('accent')}; }}
QLabel[role="pill"] {{ border: {bw}px solid {c('border_strong')}; border-radius: 10px; padding: 2px 10px;
                      background: {c('panel_alt_bg')}; }}
QLabel[role="notice"] {{ border: {bw}px solid {c('warning')}; border-radius: {radius}px; padding: {pad}px;
                        background: {c('panel_alt_bg')}; }}
QFrame[role="panel"], QGroupBox {{ background-color: {c('panel_bg')}; border: {bw}px solid {c('border')};
                                  border-radius: {radius + 2}px; }}
QGroupBox {{ margin-top: {base * 1.9:.0f}px; padding: {pad + 4}px {pad}px {pad}px {pad}px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {c('text_muted')};
                   background: transparent; }}
QFrame[role="sidebar"] {{ background-color: {c('sidebar_bg')}; border-right: {bw}px solid {c('border')}; }}
QFrame[role="header"] {{ background-color: {c('panel_bg')}; border-bottom: {bw}px solid {c('border')}; }}
QPushButton, QToolButton {{ background-color: {c('button_bg')}; color: {c('button_text')}; border: {bw}px solid {c('border')};
              border-radius: {radius}px; padding: {pad - 2}px {pad + 6}px; min-height: {base * 1.9:.0f}px; }}
QPushButton:hover, QToolButton:hover {{ background-color: {c('button_hover')}; border-color: {c('border_strong')}; }}
QPushButton:pressed, QToolButton:pressed {{ background-color: {c('button_pressed')}; }}
QPushButton:checked, QToolButton:checked {{ background-color: {c('accent')}; color: {c('accent_text')}; border-color: {c('accent')}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {c('text_muted')}; background-color: {c('panel_alt_bg')}; }}
QPushButton[role="primary"] {{ background-color: {c('accent')}; color: {c('accent_text')}; border-color: {c('accent')};
                              font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background-color: {c('accent_hover')}; }}
QPushButton[role="primary"]:disabled {{ background-color: {c('panel_alt_bg')}; color: {c('text_muted')}; border-color: {c('border')}; }}
QPushButton[role="danger"] {{ border-color: {c('danger')}; color: {c('danger')}; }}
QPushButton[role="nav"] {{ text-align: left; border: none; border-radius: {radius}px; padding: {pad}px {pad + 6}px;
                          background: transparent; color: {c('text_muted')}; font-weight: 500; }}
QPushButton[role="nav"]:hover {{ background: {c('button_hover')}; color: {c('text')}; }}
QPushButton[role="nav"]:checked {{ background: {c('panel_alt_bg')}; color: {c('accent')}; border-left: 3px solid {c('accent')}; }}
QToolButton[role="reset"] {{ padding: 0px 4px; min-height: 0px; border-radius: 4px; color: {c('text_muted')}; }}
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget, QTreeWidget, QTableWidget, QSpinBox {{
    background-color: {c('input_bg')}; border: {bw}px solid {c('border')}; border-radius: {radius}px; padding: {gap - 2}px; }}
QComboBox {{ padding: {gap - 2}px {pad}px; min-height: {base * 1.8:.0f}px; }}
QComboBox QAbstractItemView {{ background-color: {c('panel_bg')}; border: {bw}px solid {c('border_strong')};
                              selection-background-color: {c('selection')}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QHeaderView::section {{ background-color: {c('panel_alt_bg')}; color: {c('text_muted')}; border: none;
                       border-bottom: {bw}px solid {c('border')}; padding: {gap}px; font-weight: 600; }}
QTableWidget, QTreeWidget {{ gridline-color: {c('border')}; alternate-background-color: {c('panel_alt_bg')}; }}
QTableWidget::item, QTreeWidget::item, QListWidget::item {{ padding: {gap - 3}px; }}
QTableWidget::item:selected, QTreeWidget::item:selected, QListWidget::item:selected {{ background: {c('selection')}; color: {c('text')}; }}
QSlider::groove:horizontal {{ height: 6px; background: {c('slider_groove')}; border-radius: 3px;
                             border: {1 if hc else 0}px solid {c('border')}; }}
QSlider::sub-page:horizontal {{ background: {c('slider_fill')}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {c('slider_handle')}; border: 2px solid {c('slider_fill')}; width: 14px;
                             height: 14px; margin: -6px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover {{ background: {c('accent_hover')}; }}
QSlider::sub-page:horizontal:disabled {{ background: {c('border')}; }}
QProgressBar {{ border: {bw}px solid {c('border')}; border-radius: {radius}px; background: {c('input_bg')}; text-align: center;
               min-height: {base * 1.6:.0f}px; }}
QProgressBar::chunk {{ background-color: {c('accent')}; border-radius: {radius - 1}px; }}
QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border: {bw + 1}px solid {c('border_strong')};
                                               background: {c('input_bg')}; border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {c('accent')}; border-color: {c('accent')}; }}
QTabWidget::pane {{ border: {bw}px solid {c('border')}; border-radius: {radius}px; background: {c('panel_bg')}; }}
QTabBar::tab {{ background: {c('panel_alt_bg')}; border: {bw}px solid {c('border')}; padding: {gap}px {pad + 6}px;
               border-top-left-radius: {radius}px; border-top-right-radius: {radius}px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {c('panel_bg')}; color: {c('accent')}; }}
QSplitter::handle {{ background-color: {c('window_bg')}; }}
QSplitter::handle:hover {{ background-color: {c('border_strong')}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c('scrollbar')}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {c('scrollbar')}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QToolTip {{ background-color: {c('tooltip_bg')}; color: {c('tooltip_text')}; border: 1px solid {c('border_strong')};
           padding: 6px; border-radius: 4px; }}
QStatusBar {{ background: {c('sidebar_bg')}; color: {c('text_muted')}; border-top: {bw}px solid {c('border')}; }}
QMenu {{ background: {c('panel_bg')}; border: {bw}px solid {c('border_strong')}; }}
QMenu::item:selected {{ background: {c('selection')}; }}
QMessageBox QLabel {{ min-width: 320px; }}
QLineEdit:focus, QComboBox:focus, QListWidget:focus, QTreeWidget:focus, QTableWidget:focus, QTextBrowser:focus {{
    border-color: {c('accent')}; }}
QPushButton:focus, QToolButton:focus, QCheckBox:focus, QRadioButton:focus {{ outline: none; }}
QPushButton:focus {{ border-color: {c('accent')}; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {c('accent')}; }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: {c('text_muted')}; }}
QComboBox:hover, QLineEdit:hover {{ border-color: {c('border_strong')}; }}
QFrame[role="card"] {{ background-color: {c('panel_bg')}; border: {bw}px solid {c('border')}; border-radius: {radius + 4}px; }}
QFrame[role="card"]:hover {{ border-color: {c('border_strong')}; }}
QFrame[role="card"][selected="true"] {{ border: 2px solid {c('accent')}; background-color: {c('panel_alt_bg')}; }}
QFrame[role="toast"] {{ background-color: {c('tooltip_bg')}; border: 1px solid {c('border_strong')}; border-radius: 8px; }}
QFrame[role="toast"] QLabel {{ color: {c('tooltip_text')}; }}
QFrame[role="empty"] {{ background-color: {c('panel_bg')}; border: {bw}px dashed {c('border_strong')}; border-radius: 12px; }}
QLabel[role="empty-title"] {{ font-size: {base * 1.35:.1f}pt; font-weight: 600; }}
QLabel[role="badge"] {{ background-color: {c('accent')}; color: {c('accent_text')}; border-radius: 9px; padding: 1px 10px;
                       font-weight: 600; }}
QLabel[role="hint"] {{ color: {c('text_muted')}; font-style: italic; }}
QLabel[role="step"] {{ color: {c('text_muted')}; padding: 1px 0px; }}
QLabel[role="step"][done="true"] {{ color: {c('success')}; }}
QLabel[role="step"][current="true"] {{ color: {c('text')}; font-weight: 600; }}
QLabel[role="kbd"] {{ border: 1px solid {c('border_strong')}; border-radius: 4px; padding: 1px 6px;
                     background: {c('panel_alt_bg')}; font-family: monospace; }}
QProgressBar[role="thin"] {{ min-height: 3px; max-height: 3px; border: none; border-radius: 0px; background: transparent; }}
QProgressBar[role="thin"]::chunk {{ border-radius: 0px; }}
QPushButton[role="primary-large"] {{ background-color: {c('accent')}; color: {c('accent_text')}; border-color: {c('accent')};
                                    font-weight: 700; font-size: {base * 1.15:.1f}pt; padding: {pad + 2}px {pad + 14}px; }}
QPushButton[role="primary-large"]:hover {{ background-color: {c('accent_hover')}; }}
QPushButton[role="primary-large"]:disabled {{ background-color: {c('panel_alt_bg')}; color: {c('text_muted')};
                                             border-color: {c('border')}; }}
{icon_rules}
"""
