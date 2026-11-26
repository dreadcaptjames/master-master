"""Main window: workspace navigation, header, and window-level behaviour."""

from __future__ import annotations

import base64
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication, QButtonGroup,
                               QComboBox, QPlainTextEdit, QTextEdit, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton, QSplitter, QStackedWidget, QStatusBar,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, diagnostics
from ..audio_io import SUPPORTED_EXTENSIONS
from ..desktop import icon_path
from .context import AppContext
from .pages.analysis import AnalysisPage
from .pages.appearance import AppearancePage
from .pages.candidates import CandidatesPage
from .pages.details import DetailsPage
from .pages.export import ExportPage
from .pages.mastering import MasteringPage
from .icons import icon
from .widgets import Toast, label, show_shortcuts

WORKSPACES = ["Mastering", "Analysis", "Candidate Comparison", "Export", "Processing Details", "Appearance"]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(icon_path(256))))
        self.setAcceptDrops(True)
        self.setMinimumSize(1000, 640)
        root = QWidget()
        root_lay = QHBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)
        self.setCentralWidget(root)

        sidebar = QFrame()
        sidebar.setProperty("role", "sidebar")
        sidebar.setFixedWidth(224)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(10, 16, 10, 12)
        sl.setSpacing(3)
        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon(str(icon_path(64))).pixmap(30, 30))
        brand.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addWidget(label(APP_NAME, "heading"))
        brand_text.addWidget(label(f"Version {__version__}", "muted"))
        brand.addLayout(brand_text, 1)
        sl.addLayout(brand)
        sl.addSpacing(18)
        sl.addWidget(label("WORKSPACES", "muted"))
        self.nav_group = QButtonGroup(self)
        self.nav_buttons: dict[str, QPushButton] = {}
        for i, name in enumerate(WORKSPACES):
            b = QPushButton(name)
            b.setProperty("role", "nav")
            b.setCheckable(True)
            b.setIconSize(QSize(18, 18))
            b.setToolTip(f"{name} workspace (Ctrl+{i + 1})")
            b.setCursor(Qt.PointingHandCursor)
            self.nav_group.addButton(b, i)
            self.nav_buttons[name] = b
            sl.addWidget(b)
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda n=name: self.show_workspace(n))
        sl.addStretch(1)
        sl.addWidget(label("PROGRESS", "muted"))
        self.steps: list[QLabel] = []
        for text in ("Import mix", "Master", "Listen & approve", "Export"):
            st = QLabel(text)
            st.setProperty("role", "step")
            self.steps.append(st)
            sl.addWidget(st)
        sl.addSpacing(6)
        self.approval_pill = label("Not approved", "pill")
        self.approval_pill.setWordWrap(True)
        sl.addWidget(self.approval_pill)
        shortcuts_btn = QPushButton("Keyboard shortcuts  (F1)")
        shortcuts_btn.setProperty("role", "nav")
        shortcuts_btn.clicked.connect(lambda: show_shortcuts(self))
        sl.addSpacing(6)
        sl.addWidget(shortcuts_btn)
        root_lay.addWidget(sidebar)

        main = QWidget()
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        header = QFrame()
        header.setProperty("role", "header")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 10, 18, 10)
        self.page_title = label("", "title")
        self.file_label = label("No mix loaded", "muted")
        self.job_pill = label("Idle", "pill")
        self.job_pill.setToolTip("Background job status")
        hl.addWidget(self.page_title)
        hl.addSpacing(18)
        hl.addWidget(self.file_label, 1)
        hl.addWidget(self.job_pill)
        ml.addWidget(header)
        self.job_bar = QProgressBar()
        self.job_bar.setProperty("role", "thin")
        self.job_bar.setRange(0, 1000)
        self.job_bar.setTextVisible(False)
        self.job_bar.setValue(0)
        ml.addWidget(self.job_bar)
        self.stack = QStackedWidget()
        self.pages = {
            "Mastering": MasteringPage(ctx),
            "Analysis": AnalysisPage(ctx),
            "Candidate Comparison": CandidatesPage(ctx),
            "Export": ExportPage(ctx),
            "Processing Details": DetailsPage(ctx, diagnostics.as_text),
            "Appearance": AppearancePage(ctx),
        }
        for name in WORKSPACES:
            self.stack.addWidget(self.pages[name])
        ml.addWidget(self.stack, 1)
        root_lay.addWidget(main, 1)
        self.setStatusBar(QStatusBar())
        self.toast = Toast(self)

        self.nav_group.idClicked.connect(lambda i: self.show_workspace(WORKSPACES[i]))
        ctx.navigate.connect(self.show_workspace)
        ctx.approval_changed.connect(self._update_header)
        ctx.source_loaded.connect(self._update_header)
        ctx.results_changed.connect(self._update_header)
        ctx.export_finished.connect(lambda _o: self._update_header())
        ctx.runner.started.connect(lambda n: self._job(True, n))
        ctx.runner.idle.connect(lambda: self._job(False, ""))
        ctx.runner.progress.connect(self._job_progress)
        ctx.runner.finished.connect(self._job_finished)
        ctx.runner.failed.connect(lambda n, m, tb: self.toast.show_message(f"{self._job_name(n)} failed: {m}", "error", 9))
        ctx.runner.cancelled.connect(lambda n: self.toast.show_message(
            f"{self._job_name(n)} cancelled. Previous results are unchanged.", "warning"))
        ctx.log.connect(lambda level, msg: self.statusBar().showMessage(msg, 8000))
        ctx.player.message.connect(lambda msg: self.toast.show_message(msg, "warning", 8))
        ctx.theme.changed.connect(self._refresh_icons)
        self._shortcuts()
        self.restore_layout()
        self.show_workspace(ctx.prefs.last_workspace if ctx.prefs.last_workspace in WORKSPACES else "Mastering")
        self._refresh_icons()
        self._update_header()

    def _shortcuts(self) -> None:
        player = self.ctx.player
        mastering = self.pages["Mastering"]

        def add(seq, fn):
            QShortcut(QKeySequence(seq), self, activated=fn)

        add(Qt.Key_Space, self._space)
        add(Qt.Key_Left, lambda: self._unless_text(lambda: player.seek(player.engine.position_seconds - 5)))
        add(Qt.Key_Right, lambda: self._unless_text(lambda: player.seek(player.engine.position_seconds + 5)))
        add(Qt.Key_Home, lambda: self._unless_text(lambda: player.seek(0.0)))
        add(Qt.Key_A, lambda: self._unless_text(self._toggle_ab))
        add("Ctrl+O", lambda: (self.show_workspace("Mastering"), mastering.choose_source()))
        add("Ctrl+Shift+O", lambda: (self.show_workspace("Mastering"), mastering.choose_reference()))
        add("Ctrl+Return", mastering.start_mastering)
        add(Qt.Key_Escape, self.ctx.runner.cancel)
        add("Ctrl+E", lambda: self.show_workspace("Export"))
        add(Qt.Key_F1, lambda: show_shortcuts(self))

    def _unless_text(self, fn) -> None:
        """Run a transport shortcut unless the focused widget uses that key itself."""
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QAbstractSlider, QAbstractItemView, QComboBox, QAbstractSpinBox,
                              QTextEdit, QPlainTextEdit)):
            return
        fn()

    def _toggle_ab(self) -> None:
        player = self.ctx.player
        if player.master_labels:
            player.show_original(player.engine.active != "Original")

    def _refresh_icons(self) -> None:
        for name, b in self.nav_buttons.items():
            b.setIcon(icon(name, "text_muted", 18, "accent"))

    @staticmethod
    def _job_name(name: str) -> str:
        return {"import": "Import", "reference": "Reference import", "master": "Mastering", "export": "Export",
                "ffmpeg": "FFmpeg installation"}.get(name, name.capitalize())

    def _job_progress(self, fraction: float, message: str) -> None:
        self.job_bar.setValue(int(fraction * 1000))
        name = {"import": "Analysing", "reference": "Analysing reference", "master": "Mastering",
                "export": "Exporting", "ffmpeg": "Installing FFmpeg"}.get(self.ctx.runner.name, "Working")
        self.job_pill.setText(f"{name} {fraction * 100:.0f}%")
        if message:
            self.statusBar().showMessage(message)

    def _job_finished(self, name: str, result) -> None:
        s = self.ctx.session
        if name == "import" and s.source is not None:
            self.toast.show_message(f"Analysed {s.source.path.name}: {s.analysis.integrated_lufs:.1f} LUFS, "
                                    f"{s.analysis.true_peak_dbtp:.1f} dBTP. Choose settings and press Master.", "ok")
        elif name == "master":
            rec = (s.recommendation or {}).get("recommended")
            n = len(s.results)
            if n > 1:
                text = f"{n} candidates ready. Recommended: {rec}. Compare at matched loudness, then approve one."
            else:
                text = "Master ready. Compare it with the original at matched loudness, then export."
            self.toast.show_message(text, "ok", 7)
        elif name == "export":
            ok = getattr(result, "status", "") == "published"
            self.toast.show_message(f"Exported and verified {len(result.published)} file(s)." if ok else
                                    f"Export {getattr(result, 'status', 'failed').replace('_', ' ')}; "
                                    "the destination was not changed.", "ok" if ok else "error", 7)
        elif name == "reference":
            self.toast.show_message("Reference track loaded. Reference EQ influence is now available.", "ok")
        elif name == "ffmpeg":
            self.toast.show_message("FFmpeg installed and verified. MP3/M4A export is available.", "ok")

    # ------------------------------------------------------------------ navigation
    def show_workspace(self, name: str) -> None:
        if name not in self.pages:
            return
        self.stack.setCurrentWidget(self.pages[name])
        self.nav_buttons[name].setChecked(True)
        self.page_title.setText(name)
        self.ctx.prefs.last_workspace = name

    def _space(self) -> None:
        self._unless_text(self.ctx.player.toggle)

    def _job(self, running: bool, name: str) -> None:
        self.job_pill.setText(f"{self._job_name(name)}…" if running else "Idle")
        self.job_bar.setValue(0)
        self.job_bar.setVisible(True)

    def _update_header(self) -> None:
        s = self.ctx.session
        if s.source is not None:
            self.file_label.setText(f"{s.source.path.name}  ·  {s.source.sample_rate} Hz  ·  "
                                    f"{s.analysis.integrated_lufs:.1f} LUFS original")
            self.setWindowTitle(f"{s.source.path.name} — {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME)
        if s.approved_label:
            self.approval_pill.setText(f"Approved: {s.approved_label}")
        elif s.single_master:
            self.approval_pill.setText("Single master: ready to export")
        else:
            self.approval_pill.setText("Final master not approved")
        exported = any(e.get("status") == "published" for e in s.export_history)
        self.steps[2].setText("Listen" if s.single_master else "Listen & approve")
        done = [s.source is not None, bool(s.results), s.export_label is not None, exported]
        current = done.index(False) if False in done else -1
        for i, (lab, ok) in enumerate(zip(self.steps, done)):
            text = lab.text().lstrip("✓○● ").strip()
            mark = "✓" if ok else ("●" if i == current else "○")
            lab.setText(f"{mark}  {text}")
            lab.setProperty("done", "true" if ok else "false")
            lab.setProperty("current", "true" if i == current else "false")
            lab.style().unpolish(lab)
            lab.style().polish(lab)

    # ------------------------------------------------------------------ layout persistence
    def splitters(self) -> dict[str, QSplitter]:
        out = {}
        for name, page in self.pages.items():
            for i, sp in enumerate(page.findChildren(QSplitter)):
                out[f"{name}/{i}"] = sp
        return out

    def restore_layout(self) -> None:
        """Restore splitter positions, discarding states that would hide a column."""
        states = self.ctx.prefs.splitter_states or {}
        for key, sp in self.splitters().items():
            data = states.get(key)
            if not data:
                continue
            defaults = sp.sizes()
            try:
                sp.restoreState(QByteArray(base64.b64decode(data)))
            except Exception:
                continue
            if any(size < 120 for size in sp.sizes()) and sum(sp.sizes()) > 0:
                sp.setSizes(defaults)

    def ensure_columns_visible(self) -> None:
        """Expand every column of every splitter to at least its minimum width."""
        for sp in self.splitters().values():
            sizes = sp.sizes()
            if sizes and min(sizes) < 120:
                total = sum(sizes) or self.width()
                mins = [max(sp.widget(i).minimumSizeHint().width(), sp.widget(i).minimumWidth(), 200) for i in range(sp.count())]
                rest = max(0, total - sum(mins))
                sp.setSizes([m + (rest if i == 1 else 0) for i, m in enumerate(mins)])

    def save_layout(self) -> None:
        self.ctx.prefs.splitter_states = {k: base64.b64encode(bytes(sp.saveState())).decode("ascii")
                                          for k, sp in self.splitters().items()}

    # ------------------------------------------------------------------ events
    def showEvent(self, event):
        super().showEvent(event)
        self.ensure_columns_visible()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.toast.isVisible():
            self.toast.reposition()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if urls and Path(urls[0].toLocalFile()).suffix.lower() in SUPPORTED_EXTENSIONS:
                event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            self.show_workspace("Mastering")
            self.pages["Mastering"].import_source(urls[0].toLocalFile())

    def closeEvent(self, event):
        if self.ctx.runner.busy:
            if QMessageBox.question(self, APP_NAME, "A job is still running. Cancel it and quit?") != QMessageBox.Yes:
                event.ignore()
                return
            self.ctx.runner.cancel()
            self.ctx.runner.wait(15000)
        self.save_layout()
        self.ctx.save_prefs()
        self.ctx.player.shutdown()
        event.accept()
