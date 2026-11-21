"""Visual representation of the processing chain with per-stage status."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ..engine import CHAIN_GROUPS
from .theme_manager import theme_manager
from .widgets import STATUS_LABELS, status_color

SHORT_TITLES = {"cleanup": "Cleanup", "tonal": "Tonal", "dynamics": "Dynamics", "frequency": "Freq.",
                "enhancement": "Enhance", "limiting": "Limiter", "qc": "Verify", "export": "Export"}

PRIORITY = ["failed", "flagged", "partial", "applied", "bypassed", "pending"]


def group_status(stages: list) -> str:
    """Aggregate status: all bypassed -> bypassed, else the most severe other status."""
    if not stages:
        return "pending"
    statuses = {s.status for s in stages}
    if statuses == {"bypassed"}:
        return "bypassed"
    for status in PRIORITY:
        if status in statuses and status != "bypassed":
            return status
    return "pending"


class ChainView(QWidget):
    group_clicked = Signal(str)

    def __init__(self, parent=None, compact: bool = True):
        super().__init__(parent)
        self.compact = compact
        self.stages: list = []
        self.selected: Optional[str] = None
        self.setMinimumHeight(86 if compact else 150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed if compact else QSizePolicy.Preferred)
        self.setCursor(Qt.PointingHandCursor)
        self.hovered: Optional[str] = None
        self.setMouseTracking(True)
        theme_manager().changed.connect(self.update)

    def set_stages(self, stages: list) -> None:
        self.stages = list(stages or [])
        self.update()

    def set_selected(self, group: Optional[str]) -> None:
        self.selected = group
        self.update()

    def _columns(self) -> int:
        n = len(CHAIN_GROUPS)
        if self.compact and (self.width() - 8 - 14 * (n - 1)) / n < 92:
            return (n + 1) // 2
        return n

    def resizeEvent(self, event):
        if self.compact:
            rows = 1 if self._columns() == len(CHAIN_GROUPS) else 2
            want = 86 if rows == 1 else 150
            if self.height() != want:
                self.setFixedHeight(want)
        super().resizeEvent(event)

    def _boxes(self) -> list[tuple[str, str, QRectF]]:
        n = len(CHAIN_GROUPS)
        cols = self._columns()
        rows = (n + cols - 1) // cols
        gap = 14
        w = (self.width() - 8 - gap * (cols - 1)) / cols
        h = (self.height() - 8 - 8 * (rows - 1)) / rows
        out = []
        for i, (key, title) in enumerate(CHAIN_GROUPS):
            r, c = divmod(i, cols)
            out.append((key, title, QRectF(4 + c * (w + gap), 4 + r * (h + 8), w, h)))
        return out

    def paintEvent(self, event):
        tm = theme_manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        boxes = self._boxes()
        for i, (key, title, rect) in enumerate(boxes):
            stages = [s for s in self.stages if s.group == key]
            status = group_status(stages)
            col = status_color(status)
            p.setPen(QPen(tm.qcolor("accent") if key == self.selected else col, 2.2 if key == self.selected else 1.4))
            fill = tm.qcolor("button_hover") if key == self.hovered else tm.qcolor("panel_alt_bg")
            p.setBrush(fill)
            p.drawRoundedRect(rect, 7, 7)
            p.fillRect(QRectF(rect.left() + 1, rect.top() + 1, rect.width() - 2, 5), col)
            p.setPen(tm.qcolor("text"))
            p.setFont(tm.font(0.85, bold=True))
            title_rect = QRectF(rect.left() + 6, rect.top() + 9, rect.width() - 12, 30)
            fm = p.fontMetrics()
            longest = max((fm.horizontalAdvance(word) for word in title.split()), default=0)
            if longest > title_rect.width() or fm.horizontalAdvance(title) > 2 * title_rect.width():
                title = fm.elidedText(SHORT_TITLES.get(key, title), Qt.ElideRight, int(title_rect.width()))
            p.drawText(title_rect, Qt.AlignLeft | Qt.TextWordWrap, title)
            p.setFont(tm.font(0.78))
            p.setPen(col)
            status_text = STATUS_LABELS.get(status, status)
            p.drawText(QRectF(rect.left() + 6, rect.bottom() - 18, rect.width() - 12, 16), Qt.AlignLeft,
                       p.fontMetrics().elidedText(status_text, Qt.ElideRight, int(rect.width() - 12)))
            if not self.compact:
                y = rect.top() + 44
                for s in stages:
                    p.setBrush(status_color(s.status))
                    p.setPen(Qt.NoPen)
                    p.drawEllipse(QPointF(rect.left() + 11, y + 6), 4, 4)
                    p.setPen(tm.qcolor("text_muted"))
                    metrics = p.fontMetrics()
                    p.drawText(QPointF(rect.left() + 20, y + 10),
                               metrics.elidedText(s.name, Qt.ElideRight, int(rect.width() - 26)))
                    y += 18
            if i < len(boxes) - 1 and abs(boxes[i + 1][2].top() - rect.top()) < 1:
                nxt = boxes[i + 1][2]
                y = rect.center().y()
                p.setPen(QPen(tm.qcolor("border_strong"), 1.5))
                p.drawLine(QPointF(rect.right() + 2, y), QPointF(nxt.left() - 4, y))
                p.setBrush(tm.qcolor("border_strong"))
                p.drawPolygon(QPolygonF([QPointF(nxt.left() - 2, y), QPointF(nxt.left() - 7, y - 4),
                                         QPointF(nxt.left() - 7, y + 4)]))
        p.end()

    def _key_at(self, pos):
        for key, title, rect in self._boxes():
            if rect.contains(pos):
                return key, title
        return None, None

    def mouseMoveEvent(self, event):
        key, title = self._key_at(event.position())
        if key != self.hovered:
            self.hovered = key
            self.update()
            if key is None:
                QToolTip.hideText()
                return
            stages = [s for s in self.stages if s.group == key]
            lines = [f"<b>{title}</b>"]
            if not stages:
                lines.append("Not run yet.")
            for st in stages:
                lines.append(f"<span style='color:{status_color(st.status).name()}'>●</span> <b>{st.name}</b>: "
                             f"{STATUS_LABELS.get(st.status, st.status)}<br>&nbsp;&nbsp;&nbsp;{st.summary}")
            lines.append("<i>Click for decisions, measurements and parameters.</i>")
            QToolTip.showText(event.globalPosition().toPoint(), "<br>".join(lines), self)

    def leaveEvent(self, event):
        self.hovered = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        for key, _title, rect in self._boxes():
            if rect.contains(event.position()):
                self.selected = key
                self.group_clicked.emit(key)
                self.update()
                return
