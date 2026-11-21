"""Main window: workspace navigation, header, and window-level behaviour."""

from __future__ import annotations

import base64
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPushButton, QSplitter, QStackedWidget, QStatusBar, QVBoxLayout, QWidget)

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
from .widgets import label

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
        sidebar.setFixedWidth(196)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(10, 16, 10, 12)
        sl.setSpacing(4)
        title = label(APP_NAME, "heading")
        sl.addWidget(title)
        sl.addWidget(label(f"Version {__version__}", "muted"))
        sl.addSpacing(16)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons: dict[str, QPushButton] = {}
        for i, name in enumerate(WORKSPACES):
            b = QPushButton(name)
            b.setProperty("role", "nav")
            b.setCheckable(True)
            b.setToolTip(f"{name} workspace (Ctrl+{i + 1})")
            self.nav_group.addButton(b, i)
            self.nav_buttons[name] = b
            sl.addWidget(b)
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda n=name: self.show_workspace(n))
        sl.addStretch(1)
        self.approval_pill = label("Not approved", "pill")
        self.approval_pill.setWordWrap(True)
        sl.addWidget(label("Final master", "muted"))
        sl.addWidget(self.approval_pill)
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
        hl.addWidget(self.page_title)
        hl.addSpacing(18)
        hl.addWidget(self.file_label, 1)
        hl.addWidget(self.job_pill)
        ml.addWidget(header)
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

        self.nav_group.idClicked.connect(lambda i: self.show_workspace(WORKSPACES[i]))
        ctx.navigate.connect(self.show_workspace)
        ctx.approval_changed.connect(self._update_header)
        ctx.source_loaded.connect(self._update_header)
        ctx.results_changed.connect(self._update_header)
        ctx.runner.started.connect(lambda n: self._job(True, n))
        ctx.runner.idle.connect(lambda: self._job(False, ""))
        ctx.runner.progress.connect(lambda f, m: self.statusBar().showMessage(m))
        ctx.log.connect(lambda level, msg: self.statusBar().showMessage(msg, 8000))
        ctx.player.message.connect(lambda msg: self.statusBar().showMessage(msg, 10000))
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self._space)
        self.restore_layout()
        self.show_workspace(ctx.prefs.last_workspace if ctx.prefs.last_workspace in WORKSPACES else "Mastering")
        self._update_header()

    # ------------------------------------------------------------------ navigation
    def show_workspace(self, name: str) -> None:
        if name not in self.pages:
            return
        self.stack.setCurrentWidget(self.pages[name])
        self.nav_buttons[name].setChecked(True)
        self.page_title.setText(name)
        self.ctx.prefs.last_workspace = name

    def _space(self) -> None:
        if isinstance(QApplication.focusWidget(), QLineEdit):
            return
        self.ctx.player.toggle()

    def _job(self, running: bool, name: str) -> None:
        names = {"import": "Analysing", "reference": "Analysing reference", "master": "Mastering",
                 "export": "Exporting", "ffmpeg": "Installing FFmpeg"}
        self.job_pill.setText(names.get(name, name.capitalize()) + "…" if running else "Idle")

    def _update_header(self) -> None:
        s = self.ctx.session
        if s.source is not None:
            self.file_label.setText(f"{s.source.path.name}  ·  {s.source.sample_rate} Hz  ·  "
                                    f"{s.analysis.integrated_lufs:.1f} LUFS original")
        self.approval_pill.setText(f"Approved: {s.approved_label}" if s.approved_label else "Not approved")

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
