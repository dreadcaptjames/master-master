"""Processing Details workspace: stages, decisions, measurements, warnings, render history, diagnostics."""

from __future__ import annotations

import html
import json

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QHeaderView, QListWidget, QListWidgetItem, QPushButton, QSplitter, QTextBrowser, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import paths
from ...engine import CHAIN_GROUPS
from ..chain_view import ChainView
from ..context import AppContext
from ..icons import severity_icon
from ..widgets import STATUS_LABELS, DataTable, group, hbox, humanize_key, label, status_color


class DetailsPage(QWidget):
    def __init__(self, ctx: AppContext, diagnostics_fn, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.diagnostics_fn = diagnostics_fn
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        self.master_combo = QComboBox()
        outer.addLayout(hbox(label("Processing chain of", "muted"), self.master_combo, None))
        self.chain = ChainView(compact=False)
        self.chain.setMinimumHeight(150)
        outer.addWidget(self.chain)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Stage", "Status"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(False)
        left = group("Stages", self.tree)
        left.setMinimumWidth(300)
        mid = group("Decision Details", self.detail)
        mid.setMinimumWidth(400)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.warnings = QListWidget()
        self.warnings.setWordWrap(True)
        rl.addWidget(group("Warnings and Errors", self.warnings), 2)
        self.history = DataTable(["Time", "Duration (s)", "Target", "Recommended", "Results"], stretch_column=4)
        rl.addWidget(group("Render History", self.history), 2)
        self.diag = QTextBrowser()
        self.diag.setMinimumHeight(110)
        self.copy_diag = QPushButton("Copy Diagnostics")
        self.open_ws = QPushButton("Open Workspace Folder")
        self.write_report = QPushButton("Write Report Now")
        self.open_report = QPushButton("Open Latest Report")
        rl.addWidget(group("Diagnostics", self.diag, hbox(self.copy_diag, self.open_ws), hbox(self.write_report, self.open_report)), 3)
        right.setMinimumWidth(340)
        for w in (left, mid, right):
            split.addWidget(w)
        split.setStretchFactor(1, 1)
        split.setSizes([360, 700, 460])
        outer.addWidget(split, 1)

        self.master_combo.activated.connect(lambda i: ctx.select_master(self.master_combo.itemText(i)))
        self.chain.group_clicked.connect(self.show_group)
        ctx.show_group.connect(self.show_group)
        self.tree.currentItemChanged.connect(self._item_changed)
        self.copy_diag.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.diag.toPlainText()))
        self.open_ws.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir()))))
        self.write_report.clicked.connect(self._write_report)
        self.open_report.clicked.connect(self._open_report)
        for sig in (ctx.results_changed, ctx.approval_changed, ctx.export_finished):
            sig.connect(lambda *_: self.refresh())
        ctx.selection_changed.connect(lambda _l: self.refresh())
        self.refresh()

    def refresh(self) -> None:
        s = self.ctx.session
        r = s.selected_result()
        self.master_combo.blockSignals(True)
        self.master_combo.clear()
        self.master_combo.addItems(list(s.results))
        if r:
            self.master_combo.setCurrentText(r.label)
        self.master_combo.blockSignals(False)
        self.chain.set_stages(r.stages if r else [])
        self.tree.clear()
        if r:
            for key, title in CHAIN_GROUPS:
                stages = [st for st in r.stages if st.group == key]
                top = QTreeWidgetItem([title, ""])
                top.setData(0, Qt.UserRole, ("group", key))
                for st in stages:
                    child = QTreeWidgetItem([st.name, STATUS_LABELS.get(st.status, st.status)])
                    child.setForeground(1, status_color(st.status))
                    child.setData(0, Qt.UserRole, ("stage", st.key))
                    top.addChild(child)
                self.tree.addTopLevelItem(top)
                top.setExpanded(True)
            self.show_group(self.chain.selected or CHAIN_GROUPS[0][0])
        self.warnings.clear()
        if r:
            for w in r.warnings:
                QListWidgetItem(severity_icon("warning"), w, self.warnings)
            for st in r.stages:
                if st.status == "failed":
                    QListWidgetItem(severity_icon("error"), f"{st.name}: {st.summary}", self.warnings)
        for exp in s.export_history:
            for e in exp.get("errors", []):
                QListWidgetItem(severity_icon("error"), "Export: " + e, self.warnings)
        if self.warnings.count() == 0:
            QListWidgetItem(severity_icon("ok"), "No warnings.", self.warnings)
        rows = []
        for h in s.render_history:
            res = "; ".join(f"{k}: {v['integrated_lufs']:.1f} LUFS, score {v['score']}, {v['revisions']} rev."
                            for k, v in h["results"].items())
            rows.append([h["time"], h["duration_seconds"], h["settings"]["target_lufs"], h.get("recommended"), res])
        self.history.set_rows(rows)
        self.diag.setPlainText(self.diagnostics_fn())
        if r is None:
            self.detail.setHtml("<h3>No processing decisions yet</h3><p>Master a recording in the Mastering workspace. "
                                "Every stage of the chain will be listed here with whether it was applied or bypassed, "
                                "the measurements behind that decision and the parameters used.</p>")

    def show_group(self, key: str) -> None:
        self.chain.set_selected(key)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, Qt.UserRole) == ("group", key):
                self.tree.setCurrentItem(item)
                return

    def _item_changed(self, current, _previous) -> None:
        r = self.ctx.session.selected_result()
        if current is None or r is None:
            return
        kind, key = current.data(0, Qt.UserRole)
        stages = [st for st in r.stages if (st.group == key if kind == "group" else st.key == key)]
        if kind == "group":
            self.chain.set_selected(key)
        self.detail.setHtml("".join(self._stage_html(st) for st in stages) or "<p>No stages.</p>")

    def _stage_html(self, st) -> str:
        tm = self.ctx.theme
        color = status_color(st.status).name()
        muted = tm.qcolor("text_muted").name()
        border = tm.qcolor("border").name()

        def table(d: dict) -> str:
            if not d:
                return f"<p style='color:{muted}'><i>None recorded</i></p>"
            rows = "".join(
                f"<tr><td style='padding:3px 16px 3px 0; color:{muted}'>{html.escape(humanize_key(k))}</td>"
                f"<td style='padding:3px 0'>{html.escape(_fmt(v))}</td></tr>" for k, v in d.items())
            return f"<table cellspacing='0'>{rows}</table>"

        reasons = "".join(f"<li>{html.escape(x)}</li>" for x in st.reasons) or \
            f"<li style='color:{muted}'><i>No problems detected for this stage</i></li>"
        badge = (f"<span style='background:{color}; color:#000; border-radius:6px; padding:1px 8px;'>&nbsp;"
                 f"{STATUS_LABELS.get(st.status, st.status)}&nbsp;</span>")
        return (f"<h3 style='margin-bottom:2px'>{html.escape(st.name)} &nbsp;{badge}</h3>"
                f"<p style='margin-top:4px'>{html.escape(st.summary)}</p>"
                f"<p style='margin-bottom:2px'><b>Why</b></p><ul style='margin-top:0'>{reasons}</ul>"
                f"<p style='margin-bottom:2px'><b>Measurements behind the decision</b></p>{table(st.measurements)}"
                f"<p style='margin-bottom:2px'><b>Parameters</b></p>{table(st.parameters)}"
                f"<p style='color:{muted}'>Processing time {st.duration_s:.2f} s</p>"
                f"<hr style='border:0; border-top:1px solid {border}'>")

    def _write_report(self) -> None:
        try:
            j, h = self.ctx.session.write_reports()
            self.ctx.log.emit("info", f"Report written to {h}")
        except Exception as exc:
            self.ctx.log.emit("error", f"Report failed: {exc}")

    def _open_report(self) -> None:
        s = self.ctx.session
        if s.last_report is None:
            self._write_report()
        if s.last_report:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(s.last_report[1])))


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.3f}"
    if isinstance(v, (dict, list)):
        text = json.dumps(v, default=str)
        return text if len(text) < 600 else text[:600] + "…"
    return str(v)
