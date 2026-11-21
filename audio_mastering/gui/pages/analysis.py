"""Analysis workspace: original vs master measurements, dynamics timeline, passages, tonal and stereo data."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QListWidget, QListWidgetItem, QSplitter, QVBoxLayout, QWidget

from ...reports import before_after_table
from ..context import AppContext
from ..dynamics_view import DynamicsView
from ..tonal_view import TonalView
from ..waveform import format_time
from ..icons import severity_icon
from ..widgets import ContentOrEmpty, DataTable, EmptyState, group, hbox, label, signed


class AnalysisPage(QWidget):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.empty = EmptyState("No analysis yet",
                                "Import a finished mix in the Mastering workspace. The complete recording is analysed: "
                                "loudness over time, peaks, stereo image, spectral balance, transients and passages.",
                                "Go to Mastering")
        self.empty.action.clicked.connect(lambda: ctx.navigate.emit("Mastering"))
        self.container = ContentOrEmpty(self.splitter, self.empty)
        outer.addWidget(self.container)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 6, 0)
        self.master_combo = QComboBox()
        self.master_combo.setToolTip("Master or candidate compared with the original")
        ll.addLayout(hbox(label("Compare original with", "muted"), self.master_combo, None))
        self.table = DataTable(["Measurement", "Unit", "Original", "Master", "Change"], stretch_column=0)
        ll.addWidget(group("Original vs Master", self.table))
        left.setMinimumWidth(330)

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(6, 0, 6, 0)
        self.lane_boxes = {}
        toggles = []
        for key, title, *_ in DynamicsView.LANES:
            box = QCheckBox(title.split(" (")[0])
            box.setChecked(True)
            box.toggled.connect(lambda on, k=key: self.dynamics.set_lane_visible(k, on))
            self.lane_boxes[key] = box
            toggles.append(box)
        self.dynamics = DynamicsView()
        legend = label("Thin line: original · thick line: master · shaded bands: passages (click to select and seek; "
                       "orange tint = flagged).", "muted", wrap=True)
        cl.addWidget(group("Whole-Song Dynamics", hbox(*toggles, None), self.dynamics, legend))
        self.passages = DataTable(["#", "Start", "End", "Description", "Loudness Δ (LU)", "Crest Δ (dB)",
                                   "Transient Δ (dB)", "Comp GR (dB)", "Limiter GR (dB)", "Flags"], stretch_column=9)
        self.passages.setMinimumHeight(170)
        cl.addWidget(group("Passages (descriptive, relative to this song)", self.passages))
        center.setMinimumWidth(440)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)
        self.tonal = TonalView()
        rl.addWidget(group("Tonal Balance Change", self.tonal, label(
            "Bars: master minus original after normalising each to its own energy (tonal change, not level). "
            "Accent lines: reference minus original.", "muted", wrap=True)))
        self.stereo = DataTable(["Measurement", "Original", "Master"], stretch_column=0)
        rl.addWidget(group("Stereo", self.stereo))
        self.flags = QListWidget()
        self.flags.setWordWrap(True)
        rl.addWidget(group("Technical Quality Flags", self.flags))
        right.setMinimumWidth(300)

        for w in (left, center, right):
            self.splitter.addWidget(w)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([440, 900, 380])

        self.master_combo.activated.connect(lambda i: ctx.select_master(self.master_combo.itemText(i)))
        self.dynamics.passage_clicked.connect(self._passage_clicked)
        self.dynamics.seek_requested.connect(ctx.player.seek)
        self.passages.itemSelectionChanged.connect(self._row_selected)
        self.passages.cellDoubleClicked.connect(lambda r, c: ctx.player.play())
        ctx.player.position_changed.connect(self.dynamics.set_position)
        ctx.results_changed.connect(self.refresh)
        ctx.source_loaded.connect(self.refresh)
        ctx.selection_changed.connect(lambda _l: self.refresh())
        ctx.reference_changed.connect(self.refresh)
        self.refresh()

    def _passage_clicked(self, index: int) -> None:
        self.passages.blockSignals(True)
        self.passages.selectRow(index)
        self.passages.blockSignals(False)

    def _row_selected(self) -> None:
        rows = self.passages.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        passages = self.ctx.session.passages
        if 0 <= idx < len(passages):
            self.dynamics.select_passage(idx)
            self.ctx.player.seek(passages[idx].start)

    def refresh(self) -> None:
        s = self.ctx.session
        r = s.selected_result()
        self.master_combo.blockSignals(True)
        self.master_combo.clear()
        self.master_combo.addItems(list(s.results))
        if r:
            self.master_combo.setCurrentText(r.label)
        self.master_combo.blockSignals(False)
        a = s.analysis
        self.container.set_empty(a is None)
        if a is None:
            self.table.set_rows([])
            self.passages.set_rows([])
            self.dynamics.set_data(0.0)
            self.tonal.set_data({})
            self.stereo.set_rows([])
            self.flags.clear()
            return
        before = a.summary()
        after = r.analysis.summary() if r else {}
        rows = []
        for row in before_after_table(before, after):
            rows.append([row["measurement"], row["unit"], row["original"], row["master"],
                         signed(row["change"]) if row["change"] is not None else "-"])
        self.table.set_rows(rows)
        comps = {c.index: c for c in (r.passage_comparison if r else [])}
        prow, tips = [], []
        for p in s.passages:
            c = comps.get(p.index)
            prow.append([p.index + 1, format_time(p.start, True), format_time(p.end, True), p.label(),
                         signed(c.loudness_change_lu) if c else "-", signed(c.crest_change_db) if c else "-",
                         signed(c.transient_change_db) if c else "-", c.compressor_gr_mean_db if c else None,
                         c.limiter_gr_mean_db if c else None, "; ".join(c.flags) if c and c.flags else ("OK" if c else "")])
            tips.append(f"Loudness {p.loudness_lufs:.1f} LUFS, crest {p.crest_db:.1f} dB, "
                        f"{p.transient_density:.2f} transients/s, loudness spread {p.loudness_spread_lu:.1f} LU")
        self.passages.set_rows(prow, tips)
        flagged = [c.index for c in comps.values() if c.flags]
        self.dynamics.set_data(a.duration, a.series, r.analysis.series if r else None,
                               r.compressor_gr if r else None, r.limiter_gr if r else None,
                               r.gr_hop if r else 0.01, s.passages, flagged)
        ref_diff = None
        if s.reference is not None and s.reference.analysis is not None:
            ref_diff = {k: s.reference.analysis.region_levels_db[k] - a.region_levels_db[k] for k in a.region_levels_db}
        self.tonal.set_data(r.tonal_difference if r else {}, ref_diff)
        m = r.analysis if r else None
        st = []
        for title, key in (("Correlation", "correlation"), ("Side / mid energy (dB)", "side_to_mid_db"),
                           ("LF correlation <120 Hz", "lf_correlation"), ("LF side / mid (dB)", "lf_side_to_mid_db"),
                           ("Mono fold-down change (dB)", "mono_fold_change_db")):
            st.append([title, getattr(a, key), getattr(m, key) if m else None])
        self.stereo.set_rows(st)
        self.flags.clear()
        for f in a.flags:
            QListWidgetItem(f"[Original] {f['message']}", self.flags)
        if r:
            for f in r.analysis.flags:
                QListWidgetItem(f"[{r.label}] {f['message']}", self.flags)
            for w in r.warnings:
                QListWidgetItem(f"⚠ [{r.label}] {w}", self.flags)
            if r.passage_summary.get("contrast_warning"):
                QListWidgetItem("⚠ " + r.passage_summary["contrast_warning"], self.flags)
