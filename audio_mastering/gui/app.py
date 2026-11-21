"""QApplication bootstrap, startup smoke test and GUI entry point."""

from __future__ import annotations

import logging
import os
import sys
from typing import Optional

from .. import APP_ID, APP_NAME, ORG_NAME, __version__, paths
from ..desktop import icon_path, prepare_process
from ..settings import load_preferences

log = logging.getLogger(__name__)


def _setup_logging() -> None:
    logfile = paths.logs_dir() / "application.log"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(logfile, encoding="utf-8")])


def create_app(argv: Optional[list[str]] = None):
    prepare_process()
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(str(icon_path(256))))
    app.setStyle("Fusion")
    return app


def build_window(open_audio_device: bool = True):
    from .context import AppContext
    from .main_window import MainWindow
    from .theme_manager import theme_manager

    prefs = load_preferences()
    theme_manager().apply(prefs)
    ctx = AppContext(prefs, open_audio_device=open_audio_device)
    window = MainWindow(ctx)
    ctx.player.refresh_devices()
    return window, ctx


def smoke_test() -> int:
    """Start the GUI without user interaction and verify core components.

    Used by the build scripts against the packaged executable.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = create_app([sys.argv[0]])
    window, ctx = build_window(open_audio_device=False)
    window.resize(1440, 900)
    window.show()
    app.processEvents()
    problems = []
    if len(window.pages) != 6:
        problems.append("workspaces missing")
    if len(ctx.theme.available) < 5:
        problems.append(f"only {len(ctx.theme.available)} themes found")
    if not icon_path(256).exists():
        problems.append("application icon missing")
    for name in ctx.theme.available:
        ctx.prefs.theme = name
        ctx.theme.apply(ctx.prefs)
        app.processEvents()
    import numpy as np  # noqa: F401
    import scipy.signal  # noqa: F401
    import soundfile  # noqa: F401

    from ..testsignals import generate_programme
    from ..analysis import analyze

    a = analyze(generate_programme(22050, 2.0), 22050)
    if not (-40 < a.integrated_lufs < 0):
        problems.append("analysis returned implausible loudness")
    window.close()
    app.processEvents()
    print("SMOKE TEST " + ("FAILED: " + "; ".join(problems) if problems else "PASSED"))
    return 1 if problems else 0


def run(argv: Optional[list[str]] = None, initial_file: Optional[str] = None) -> int:
    _setup_logging()
    app = create_app(argv)
    window, ctx = build_window()
    window.showMaximized()
    if initial_file:
        window.pages["Mastering"].import_source(initial_file)
    code = app.exec()
    return int(code)


def main() -> int:
    from ..__main__ import main as cli_main

    return cli_main()
