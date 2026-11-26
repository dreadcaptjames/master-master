"""Candidate comparison: measurements, technical scores, revisions, A/B and final approval."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QVBoxLayout, QWidget)

from ...candidates import CANDIDATES, comparison_table, find_definition
from ..context import AppContext
from ..transport import TransportBar
from ..widgets import ContentOrEmpty, DataTable, EmptyState, group, hbox, humanize_key, label


class ScoreBars(QWidget):
    """Painted bars for score components (cheap to update, never overlaps)."""

    ROW = 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[tuple[str, float, float]] = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(4)

    def set_items(self, items: list[tuple[str, float, float]]) -> None:
        self.items = items
        self.setFixedHeight(max(4, len(items) * self.ROW + 4))
        tips = [f"{n}: {v:.1f} / 100 (weight {w * 100:.0f}%)" for n, v, w in items]
        self.setToolTip("Technical score components\n" + "\n".join(tips))
        self.update()

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter

        from ..theme_manager import theme_manager

        tm = theme_manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(tm.font(0.85))
        label_w = min(130, self.width() * 0.42)
        for i, (name, value, _w) in enumerate(self.items):
            y = 2 + i * self.ROW
            p.setPen(tm.qcolor("text_muted"))
            p.drawText(QRectF(0, y, label_w - 6, self.ROW), Qt.AlignVCenter | Qt.AlignLeft, name)
            bar = QRectF(label_w, y + 5, self.width() - label_w - 36, self.ROW - 10)
            p.setPen(Qt.NoPen)
            p.setBrush(tm.qcolor("slider_groove"))
            p.drawRoundedRect(bar, 3, 3)
            fill = QRectF(bar.left(), bar.top(), bar.width() * max(0.0, min(1.0, value / 100.0)), bar.height())
            p.setBrush(tm.qcolor("status_applied" if value >= 70 else "status_partial" if value >= 40 else "status_failed"))
            p.drawRoundedRect(fill, 3, 3)
            p.setPen(tm.qcolor("text"))
            p.drawText(QRectF(bar.right() + 4, y, 32, self.ROW), Qt.AlignVCenter | Qt.AlignRight, f"{value:.0f}")
        p.end()


class CandidateCard(QFrame):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.label_text = ""
        self.setProperty("role", "card")
        self.setProperty("selected", "false")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        self.title = label("", "heading")
        self.badge = label("", "badge")
        self.objective = label("", "muted", wrap=True)
        self.score = label("", "title")
        self.score.setToolTip("Technical score: weighted combination of the measured components below. It is not a "
                              "measure of perceived audio quality.")
        self.metrics = QLabel()
        self.metrics.setTextFormat(Qt.RichText)
        self.metrics.setWordWrap(True)
        self.bars = ScoreBars()
        self.listen_btn = QPushButton("Listen")
        self.listen_btn.setToolTip("Switch playback to this candidate (keeps the position)")
        self.select_btn = QPushButton("Select")
        self.select_btn.setCheckable(True)
        self.select_btn.setToolTip("Make this the selected master for analysis, approval and export")
        lay.addLayout(hbox(self.title, None, self.badge))
        lay.addWidget(self.objective)
        lay.addLayout(hbox(self.score, label("/ 100 technical", "muted"), None))
        lay.addWidget(self.metrics)
        lay.addWidget(self.bars)
        lay.addStretch(1)
        lay.addLayout(hbox(self.listen_btn, self.select_btn))
        self.listen_btn.clicked.connect(self._listen)
        self.select_btn.clicked.connect(lambda: ctx.select_master(self.label_text))

    def _listen(self) -> None:
        self.ctx.player.select_source(self.label_text)
        if not self.ctx.player.engine.playing:
            self.ctx.player.play()

    def set_result(self, r, recommended: bool, selected: bool) -> None:
        self.label_text = r.label
        self.title.setText(r.label)
        d = find_definition(r.label)
        self.objective.setText(d.objective if d else "Single master rendered with the current settings.")
        self.badge.setText("Recommended" if recommended else "")
        self.badge.setVisible(recommended)
        sc = r.score or {}
        self.score.setText(f"{sc.get('total', 0):.1f}")
        m = r.metrics
        warn = "" if sc.get("eligible", True) else "<br><b>Not eligible:</b> " + "; ".join(sc.get("hard_failures", []))
        self.metrics.setText(
            f"<table cellspacing='2'>"
            f"<tr><td>Loudness</td><td align='right'><b>{m['integrated_lufs']:.1f}</b> LUFS</td></tr>"
            f"<tr><td>True peak</td><td align='right'>{m['true_peak_dbtp']:.2f} dBTP</td></tr>"
            f"<tr><td>Loudness range</td><td align='right'>{m['loudness_range_lu']:.1f} LU</td></tr>"
            f"<tr><td>Crest factor</td><td align='right'>{m['crest_factor_db']:.1f} dB</td></tr>"
            f"<tr><td>Transient change</td><td align='right'>{m['transient_change_db']:+.1f} dB</td></tr>"
            f"<tr><td>Limiter GR (99.5%)</td><td align='right'>{m['limiter_gr_p995_db']:.1f} dB</td></tr>"
            f"<tr><td>Revisions accepted</td><td align='right'>{sum(1 for x in r.revisions if x.accepted)} / {len(r.revisions)}</td></tr>"
            f"</table>{warn}")
        self.bars.set_items([(n.replace("_", " ").capitalize(), v, sc.get("weights", {}).get(n, 0.0))
                             for n, v in sc.get("components", {}).items()])
        self.select_btn.setChecked(selected)
        self.select_btn.setText("✓ Selected" if selected else "Select")
        approved = self.ctx.session.approved_label == r.label
        if approved:
            self.badge.setText("Approved" if not recommended else "Recommended · Approved")
            self.badge.setVisible(True)
        if self.property("selected") != ("true" if selected else "false"):
            self.setProperty("selected", "true" if selected else "false")
            self.style().unpolish(self)
            self.style().polish(self)


class CandidatesPage(QWidget):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.empty = EmptyState("No candidates yet",
                                "Master the imported mix to compare candidates. With 'Generate three candidates' enabled, "
                                "Dynamic, Balanced and Dense versions are rendered independently and measured the same "
                                "way, so you can listen and choose.", "Go to Mastering")
        self.empty.action.clicked.connect(lambda: ctx.navigate.emit("Mastering"))
        self.container = ContentOrEmpty(scroll, self.empty)
        page.setContentsMargins(12, 12, 12, 12)
        page.addWidget(self.container)
        body = QWidget()
        scroll.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 6, 0)
        outer.setSpacing(10)
        self.recommendation = label("Render masters from the Mastering workspace to compare candidates.", "notice", wrap=True)
        outer.addWidget(self.recommendation)
        self.cards_row = QHBoxLayout()
        self.cards_row.setSpacing(12)
        self.cards = [CandidateCard(ctx) for _ in CANDIDATES]
        for c in self.cards:
            self.cards_row.addWidget(c)
        outer.addLayout(self.cards_row, 0)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.table = DataTable(["Metric", "Unit"], stretch_column=0)
        self.revisions = DataTable(["Candidate", "#", "Problem detected", "Parameter", "Previous", "Revised",
                                    "Score before*", "Score after*", "Decision", "Explanation"], stretch_column=9)
        self.tradeoffs = label("", "muted", wrap=True)
        left = group("Technical Comparison", self.table, self.tradeoffs)
        left.setMinimumWidth(420)
        right = group("Adaptive Revision History", self.revisions, label(
            "* Revision scores are measured against each candidate's own objective (its loudness target); the cards "
            "score every candidate against your requested settings.", "muted", wrap=True))
        right.setMinimumWidth(480)
        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setSizes([600, 800])
        self.splitter.setMinimumHeight(300)
        outer.addWidget(self.splitter, 1)
        self.transport = TransportBar(ctx.player, show_devices=False)
        self.listened = QCheckBox("I have listened to the selected master and compared it with the original at matched loudness")
        self.approve_btn = QPushButton("Approve as Final Master")
        self.approve_btn.setProperty("role", "primary")
        self.approve_btn.setToolTip("Explicit listening approval. Export uses only the approved master.")
        self.revoke_btn = QPushButton("Revoke Approval")
        self.approval_label = label("No master approved.", "pill")
        self.listen_group = group("A/B Listening and Approval", self.transport,
                              hbox(self.listened, None, self.approval_label, self.revoke_btn, self.approve_btn))
        outer.addWidget(self.listen_group)
        self.listened.toggled.connect(self._update_buttons)
        self.approve_btn.clicked.connect(self._approve)
        self.revoke_btn.clicked.connect(self._revoke)
        ctx.results_changed.connect(self.refresh)
        ctx.selection_changed.connect(lambda _l: self.refresh())
        ctx.approval_changed.connect(self.refresh)
        self.refresh()

    def _approve(self) -> None:
        label_ = self.ctx.session.approve()
        self.ctx.log.emit("info", f"Final master approved after listening: {label_}")
        self.ctx.approval_changed.emit()

    def _revoke(self) -> None:
        self.ctx.session.revoke_approval()
        self.ctx.approval_changed.emit()

    def _update_buttons(self) -> None:
        s = self.ctx.session
        needs = s.requires_approval
        for w in (self.listened, self.approve_btn, self.revoke_btn):
            w.setVisible(needs)
        self.listen_group.setTitle("A/B Listening and Approval" if needs or not s.results else "A/B Listening")
        has = s.selected_result() is not None
        self.approve_btn.setEnabled(has and self.listened.isChecked() and s.approved_label != s.selected_label)
        self.revoke_btn.setEnabled(s.approved_label is not None)

    def refresh(self) -> None:
        s = self.ctx.session
        results = list(s.results.values())
        self.container.set_empty(not results)
        rec = (s.recommendation or {}).get("recommended")
        for i, card in enumerate(self.cards):
            if i < len(results):
                card.show()
                card.set_result(results[i], results[i].label == rec, results[i].label == s.selected_label)
            else:
                card.hide()
        if results:
            self.recommendation.setText(
                "<b>Recommendation:</b> " + (s.recommendation or {}).get("explanation", "") +
                "<br><i>Scores are technical indicators derived from measurements; they do not measure perceived "
                "quality. You decide which master is final.</i>")
        else:
            self.recommendation.setText("Render masters from the Mastering workspace to compare candidates.")
        rows = comparison_table(results) if results else []
        headers = ["Metric", "Unit"] + [r.label for r in results]
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.set_rows([[row["metric"], row["unit"]] + [row["values"][r.label] for r in results] for row in rows])
        self.tradeoffs.setText("<br>".join((s.recommendation or {}).get("tradeoffs", [])))
        rev_rows, tips = [], []
        for r in results:
            for rev in r.revisions:
                rev_rows.append([r.label, rev.attempt, rev.problem, humanize_key(rev.parameter), rev.previous_value,
                                 rev.revised_value,
                                 rev.score_before, rev.score_after, "Accepted" if rev.accepted else "Rejected",
                                 rev.explanation])
                tips.append("Before: " + ", ".join(f"{k}={v}" for k, v in rev.measurements_before.items()) +
                            "\nAfter: " + ", ".join(f"{k}={v}" for k, v in rev.measurements_after.items()))
        if results and not rev_rows:
            enabled = any(r.settings.adaptive_revisions for r in results)
            rev_rows = [["-", "", "No revisions were needed" if enabled else "Adaptive revisions disabled",
                         "", None, None, None, None, "", ""]]
        self.revisions.set_rows(rev_rows, tips)
        if s.approved_label:
            self.approval_label.setText(f"✓ Approved: {s.approved_label}")
        elif s.single_master:
            self.approval_label.setText("Single master: no approval needed, ready to export")
        else:
            self.approval_label.setText("Not approved yet")
        self.approve_btn.setToolTip("Tick the listening confirmation first." if not self.listened.isChecked()
                                    else "Approve the selected master for export.")
        if s.approved_label != s.selected_label:
            self.listened.setChecked(False)
        self._update_buttons()
