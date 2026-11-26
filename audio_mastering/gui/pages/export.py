"""Export workspace: formats, quality, destination, verified publication."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QLineEdit, QListWidget, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from ... import ffmpeg_manager
from ...export import FORMATS, OVERWRITE_REPLACE, OVERWRITE_SUFFIX, ExportRequest, conflicts, planned_names, restore_last_replaced
from ..context import AppContext
from ..widgets import group, hbox, label, status_color

SAMPLE_RATES = [("Keep source sample rate", 0), ("44.1 kHz", 44100), ("48 kHz", 48000), ("88.2 kHz", 88200),
                ("96 kHz", 96000)]
POLICIES = [("Ask when files exist", "ask"), ("Keep existing, add numbered name", "suffix"),
            ("Replace existing (old file backed up privately)", "replace")]


class ExportPage(QWidget):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        outer.addWidget(splitter)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(12)
        self.approval = label("", "notice", wrap=True)
        self.approval.setTextFormat(Qt.RichText)
        ll.addWidget(self.approval)
        self.format_boxes: dict[str, QCheckBox] = {}
        fmt_widgets = []
        for key, fmt in FORMATS.items():
            box = QCheckBox(fmt.label)
            tip = {"wav16": "CD-standard 16-bit PCM with TPDF dither.", "wav24": "24-bit PCM, recommended for distribution masters.",
                   "wav32f": "32-bit floating point, full internal precision.",
                   "mp3": "320 kbps stereo MP3 encoded from the high-resolution master (requires FFmpeg).",
                   "m4a": "256 kbps stereo AAC in an M4A container (requires FFmpeg)."}[key]
            box.setToolTip(tip)
            box.setChecked(key in ctx.prefs.export_formats)
            box.toggled.connect(self._formats_changed)
            self.format_boxes[key] = box
            fmt_widgets.append(box)
        ll.addWidget(group("Output Formats", *fmt_widgets, spacing=4))
        self.rate_combo = QComboBox()
        for text, value in SAMPLE_RATES:
            self.rate_combo.addItem(text, value)
        idx = max(0, self.rate_combo.findData(ctx.prefs.export_sample_rate))
        self.rate_combo.setCurrentIndex(idx)
        self.rate_combo.setToolTip("The source rate is preserved unless you explicitly choose a conversion. "
                                   "MP3 is limited to 48 kHz by the format.")
        self.dither_box = QCheckBox("TPDF dither for 16/24-bit PCM (recommended)")
        self.dither_box.setChecked(ctx.prefs.export_dither)
        ll.addWidget(group("Audio Quality", self.rate_combo, self.dither_box))
        self.dest_edit = QLineEdit(ctx.prefs.output_directory)
        self.dest_edit.setReadOnly(True)
        self.dest_edit.setPlaceholderText("Choose a destination folder")
        self.browse_btn = QPushButton("Browse…")
        self.policy_combo = QComboBox()
        for text, value in POLICIES:
            self.policy_combo.addItem(text, value)
        self.policy_combo.setCurrentIndex(max(0, self.policy_combo.findData(ctx.prefs.export_overwrite)))
        self.names_list = QListWidget()
        self.names_list.setMaximumHeight(96)
        ll.addWidget(group("Destination", hbox(self.dest_edit, self.browse_btn), self.policy_combo,
                           label("Files that will be created (only final audio files are written here):", "muted", wrap=True),
                           self.names_list))
        self.ffmpeg_label = label("", "muted", wrap=True)
        self.ffmpeg_install = QPushButton("Install FFmpeg…")
        self.ffmpeg_recheck = QPushButton("Check Again")
        self.export_btn = QPushButton("Export Master")
        self.export_btn.setProperty("role", "primary-large")
        self.export_btn.setMinimumHeight(42)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setProperty("role", "danger")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.status = label("", "muted", wrap=True)
        ll.addWidget(group("Export", hbox(self.export_btn, self.cancel_btn), self.progress, self.status))
        ll.addWidget(group("FFmpeg (MP3 / M4A)", self.ffmpeg_label, hbox(self.ffmpeg_install, self.ffmpeg_recheck, None)))
        ll.addStretch(1)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setWidget(left)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(max(380, left.minimumSizeHint().width() + 18))

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)
        self.results = QTreeWidget()
        self.results.setHeaderLabels(["File / check", "Status", "Detail"])
        self.results.setColumnWidth(0, 280)
        self.results.setColumnWidth(1, 90)
        rl.addWidget(group("Technical Export Validation (re-opened files)", self.results), 3)
        self.errors = QListWidget()
        self.errors.setWordWrap(True)
        rl.addWidget(group("Status and Errors", self.errors), 1)
        self.open_dest = QPushButton("Open Destination Folder")
        self.restore_btn = QPushButton("Restore Files Replaced by Last Export")
        self.restore_btn.setToolTip("Puts back files that a 'Replace' export moved into the private backup area.")
        self.report_btn = QPushButton("Open Engineering Report")
        self.report_btn.setToolTip("Reports are stored in the application's private workspace, not in the output folder.")
        rl.addLayout(hbox(self.open_dest, self.restore_btn, self.report_btn, None))
        rl.addWidget(label("Technical validation confirms measurable properties only. A final listening evaluation is "
                           "necessary before commercial release.", "muted", wrap=True))
        right.setMinimumWidth(460)
        splitter.addWidget(left_scroll)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([480, 900])

        self.browse_btn.clicked.connect(self._browse)
        self.policy_combo.activated.connect(self._save)
        self.rate_combo.activated.connect(self._save)
        self.dither_box.toggled.connect(self._save)
        self.export_btn.clicked.connect(self.start_export)
        self.cancel_btn.clicked.connect(ctx.runner.cancel)
        self.ffmpeg_install.clicked.connect(self.install_ffmpeg)
        self.ffmpeg_recheck.clicked.connect(lambda: self.refresh_ffmpeg(True))
        self.open_dest.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.dest_edit.text())))
        self.restore_btn.clicked.connect(self._restore)
        self.report_btn.clicked.connect(self._open_report)
        ctx.runner.progress.connect(self._progress)
        ctx.runner.finished.connect(self._finished)
        ctx.runner.failed.connect(self._failed)
        ctx.runner.cancelled.connect(self._cancelled)
        ctx.runner.idle.connect(self.update_state)
        ctx.runner.started.connect(lambda _n: self.update_state())
        ctx.approval_changed.connect(self.update_state)
        ctx.results_changed.connect(self.update_state)
        ctx.source_loaded.connect(self.update_state)
        self.refresh_ffmpeg(False)
        self.update_state()

    # ------------------------------------------------------------------ state
    def selected_formats(self) -> list[str]:
        return [k for k, b in self.format_boxes.items() if b.isChecked()]

    def _formats_changed(self) -> None:
        self._save()
        self.update_state()

    def _save(self, *_):
        p = self.ctx.prefs
        p.export_formats = self.selected_formats() or ["wav24"]
        p.export_sample_rate = int(self.rate_combo.currentData() or 0)
        p.export_dither = self.dither_box.isChecked()
        p.export_overwrite = self.policy_combo.currentData()
        p.output_directory = self.dest_edit.text()
        self.ctx.save_prefs()

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose Destination Folder", self.dest_edit.text() or str(Path.home()))
        if path:
            self.dest_edit.setText(path)
            self._save()
            self.update_state()

    def _request(self) -> ExportRequest | None:
        s = self.ctx.session
        label = s.export_label
        if s.source is None or label is None:
            return None
        r = s.results[label]
        return ExportRequest(audio=r.audio, sample_rate=r.sample_rate, base_name=s.source.name,
                             destination=Path(self.dest_edit.text() or "."), formats=self.selected_formats(),
                             output_sample_rate=int(self.rate_combo.currentData() or 0) or None)

    def refresh_ffmpeg(self, refresh: bool) -> None:
        st = ffmpeg_manager.status(refresh=refresh)
        self._ffmpeg = st
        self.ffmpeg_label.setText(st.describe())
        self.ffmpeg_install.setVisible(not st.available)
        self.update_state()

    def update_state(self) -> None:
        s = self.ctx.session
        busy = self.ctx.runner.busy
        if s.approved_label:
            self.approval.setText(f"Approved master: <b>{s.approved_label}</b>. Exports use this master only.")
        elif s.single_master:
            self.approval.setText("Single master ready to export. No selection or approval step is needed; "
                                  "a final listening check is still recommended.")
        elif s.results:
            self.approval.setText("Several candidates were rendered. Listen and approve one in the Candidate "
                                  "Comparison workspace to choose what is exported.")
        else:
            self.approval.setText("Master a recording first. With a single master you can export directly; "
                                  "with three candidates you approve one first.")
        self.names_list.clear()
        req = self._request()
        if req is not None and req.formats:
            for _, name in planned_names(req):
                exists = (req.destination / name).exists() if self.dest_edit.text() else False
                self.names_list.addItem(name + ("   (exists)" if exists else ""))
        needs_ffmpeg = any(FORMATS[f].lossy for f in self.selected_formats())
        ffmpeg_ok = getattr(self, "_ffmpeg", None) is not None and self._ffmpeg.available
        ok = (req is not None and bool(self.selected_formats()) and bool(self.dest_edit.text())
              and Path(self.dest_edit.text()).is_dir() and (ffmpeg_ok or not needs_ffmpeg) and not busy)
        self.export_btn.setEnabled(ok)
        exporting = busy and self.ctx.runner.name in ("export", "ffmpeg")
        self.cancel_btn.setEnabled(exporting)
        self.cancel_btn.setVisible(exporting)
        self.progress.setVisible(exporting or self.progress.value() > 0)
        if self.results.topLevelItemCount() == 0:
            placeholder = QTreeWidgetItem(["No export yet", "", "Every exported file is re-opened and checked "
                                           "(decoding, duration, channels, loudness, true peak, waveform match)."])
            placeholder.setForeground(0, self.palette().placeholderText())
            self.results.addTopLevelItem(placeholder)
        self.ffmpeg_install.setEnabled(not busy)
        reason = ""
        if req is None:
            reason = ("Master a recording to enable export." if not s.results else
                      "Approve one of the candidates in Candidate Comparison to enable export.")
        elif not self.selected_formats():
            reason = "Select at least one output format."
        elif not self.dest_edit.text():
            reason = "Choose a destination folder."
        elif not Path(self.dest_edit.text()).is_dir():
            reason = "The destination folder no longer exists; choose another."
        elif needs_ffmpeg and not ffmpeg_ok:
            reason = "MP3/M4A need FFmpeg. Install it below or deselect those formats."
        if not busy and (reason or self.status.text().startswith(("Approve", "Select", "Choose", "The destination",
                                                                    "MP3/M4A", "Ready"))):
            self.status.setText(reason or f"Ready to export {len(self.selected_formats())} file(s).")
        self.export_btn.setToolTip(reason or "Render, verify and publish the approved master.")

    # ------------------------------------------------------------------ export
    def start_export(self) -> bool:
        req = self._request()
        if req is None:
            return False
        policy = self.policy_combo.currentData()
        existing = conflicts(req)
        if existing and policy == "ask":
            box = QMessageBox(self)
            box.setWindowTitle("Files Already Exist")
            box.setText("These files already exist in the destination:\n\n" + "\n".join(p.name for p in existing))
            box.setInformativeText("Existing masters are never replaced silently.")
            keep = box.addButton("Keep Both (numbered names)", QMessageBox.AcceptRole)
            replace = box.addButton("Replace (back up old files)", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is keep:
                policy = OVERWRITE_SUFFIX
            elif box.clickedButton() is replace:
                policy = OVERWRITE_REPLACE
            else:
                return False
        elif policy == "ask":
            policy = OVERWRITE_SUFFIX
        fmts = self.selected_formats()
        dest = self.dest_edit.text()
        rate = int(self.rate_combo.currentData() or 0) or None
        dither = self.dither_box.isChecked()
        self.errors.clear()
        return self.ctx.runner.start("export", lambda progress: self.ctx.session.export(
            dest, fmts, rate, dither, policy, progress))

    def _progress(self, fraction: float, message: str) -> None:
        if self.ctx.runner.name in ("export", "ffmpeg"):
            self.progress.setValue(int(fraction * 1000))
            self.status.setText(message)

    def _finished(self, name: str, outcome) -> None:
        if name == "ffmpeg":
            self.status.setText("FFmpeg installed and verified.")
            self.refresh_ffmpeg(True)
            return
        if name != "export":
            return
        self.progress.setValue(1000 if outcome.status == "published" else 0)
        self.show_outcome(outcome)
        self.ctx.export_finished.emit(outcome)
        self.update_state()

    def show_outcome(self, outcome) -> None:
        self.results.clear()
        self.errors.clear()
        for rep in outcome.reports:
            top = QTreeWidgetItem([Path(rep.path).name, rep.status.upper(), rep.path])
            top.setForeground(1, status_color(rep.status))
            for c in rep.checks:
                child = QTreeWidgetItem([c.name, c.status, c.message])
                child.setToolTip(2, c.message)
                child.setForeground(1, status_color(c.status))
                top.addChild(child)
            self.results.addTopLevelItem(top)
            top.setExpanded(rep.status != "pass")
        if outcome.status == "published":
            self.status.setText(f"Published {len(outcome.published)} file(s) to the destination.")
            self.errors.addItem(f"Export complete: {len(outcome.published)} file(s) published and verified.")
            for b in outcome.backups:
                self.errors.addItem(f"Previous file backed up privately: {Path(b['original']).name}")
        else:
            self.status.setText(f"Export {outcome.status.replace('_', ' ')}. The destination was not changed.")
        for e in outcome.errors:
            self.errors.addItem("✖ " + e)
        for rep in outcome.reports:
            for w in rep.warnings:
                self.errors.addItem(f"⚠ {Path(rep.path).name}: {w}")

    def _failed(self, name: str, message: str, tb: str) -> None:
        if name in ("export", "ffmpeg"):
            self.progress.setValue(0)
            self.status.setText(message)
            self.errors.addItem("✖ " + message)
            QMessageBox.warning(self, "Export" if name == "export" else "FFmpeg", message)

    def _cancelled(self, name: str) -> None:
        if name in ("export", "ffmpeg"):
            self.progress.setValue(0)
            self.status.setText("Cancelled. Temporary files were removed; the destination was not changed.")

    # ------------------------------------------------------------------ extras
    def install_ffmpeg(self) -> None:
        try:
            plan = ffmpeg_manager.download_plan()
        except ffmpeg_manager.FFmpegInstallError as exc:
            QMessageBox.warning(self, "FFmpeg", str(exc))
            return
        text = (f"{ffmpeg_manager.WHY_NEEDED}\n\nDownload FFmpeg {plan['version']} for {plan['platform']} "
                f"({plan['size'] / 1e6:.0f} MB) from:\n{plan['url']}\n\nThe file is verified with SHA-256 "
                f"{plan['sha256'][:16]}… and installed privately into:\n{ffmpeg_manager.private_install_dir()}\n\n"
                f"No system packages are changed and no administrator rights are needed.\nLicense: {plan['license']}")
        if QMessageBox.question(self, "Download FFmpeg?", text) != QMessageBox.Yes:
            return
        self.ctx.runner.start("ffmpeg", lambda progress: ffmpeg_manager.install(progress.update, progress.cancel))

    def _restore(self) -> None:
        restored = restore_last_replaced()
        if restored:
            QMessageBox.information(self, "Restore", "Restored:\n" + "\n".join(restored))
        else:
            QMessageBox.information(self, "Restore", "No replaced files are waiting to be restored.")
        self.update_state()

    def _open_report(self) -> None:
        s = self.ctx.session
        try:
            _, html_path = s.last_report or s.write_reports()
        except Exception as exc:
            QMessageBox.warning(self, "Report", f"Could not write report: {exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(html_path)))
