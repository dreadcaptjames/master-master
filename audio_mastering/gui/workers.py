"""Background execution of analysis, mastering and export jobs."""

from __future__ import annotations

import logging
import time
import traceback
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from ..jobs import CancelledError, CancelToken, Progress

log = logging.getLogger(__name__)


class _Worker(QObject):
    progress = Signal(float, str)
    finished = Signal(object)
    failed = Signal(str, str)
    cancelled = Signal()

    def __init__(self, fn: Callable[[Progress], object], token: CancelToken):
        super().__init__()
        self.fn = fn
        self.token = token
        self._last = 0.0

    def _report(self, fraction: float, message: str) -> None:
        now = time.monotonic()
        if now - self._last >= 0.05 or fraction >= 1.0:
            self._last = now
            self.progress.emit(fraction, message)

    def run(self) -> None:
        try:
            result = self.fn(Progress(self._report, 0.0, 1.0, self.token))
        except CancelledError:
            self.cancelled.emit()
        except Exception as exc:  # reported to the GUI, never crashes the app
            log.exception("Background job failed")
            self.failed.emit(str(exc) or exc.__class__.__name__, traceback.format_exc())
        else:
            self.finished.emit(result)


class JobRunner(QObject):
    """Runs one job at a time on a QThread with progress and cancellation."""

    started = Signal(str)
    progress = Signal(float, str)
    finished = Signal(str, object)
    failed = Signal(str, str, str)
    cancelled = Signal(str)
    idle = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread: Optional[QThread] = None
        self._worker: Optional[_Worker] = None
        self._token: Optional[CancelToken] = None
        self.name = ""

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def start(self, name: str, fn: Callable[[Progress], object]) -> bool:
        if self.busy:
            return False
        self.name = name
        self._token = CancelToken()
        self._thread = QThread()
        self._worker = _Worker(fn, self._token)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        # Bound slots of this (GUI-thread) object => queued connections across threads.
        self._worker.progress.connect(self._on_progress, Qt.QueuedConnection)
        self._worker.finished.connect(self._on_finished, Qt.QueuedConnection)
        self._worker.failed.connect(self._on_failed, Qt.QueuedConnection)
        self._worker.cancelled.connect(self._on_cancelled, Qt.QueuedConnection)
        self._thread.start()
        self.started.emit(name)
        return True

    @Slot(float, str)
    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.emit(fraction, message)

    @Slot(object)
    def _on_finished(self, result) -> None:
        self._done("finished", result)

    @Slot(str, str)
    def _on_failed(self, message: str, tb: str) -> None:
        self._done("failed", (message, tb))

    @Slot()
    def _on_cancelled(self) -> None:
        self._done("cancelled", None)

    def cancel(self) -> None:
        if self._token is not None:
            self._token.cancel()

    def _done(self, kind: str, payload) -> None:
        name = self.name
        thread = self._thread
        self._thread = None
        self._worker = None
        self._token = None
        if thread is not None:
            thread.quit()
            thread.wait(5000)
        if kind == "finished":
            self.finished.emit(name, payload)
        elif kind == "failed":
            self.failed.emit(name, payload[0], payload[1])
        else:
            self.cancelled.emit(name)
        self.idle.emit()

    def wait(self, timeout_ms: int = 60000) -> None:
        """Block until the current job ends (used by tests and on shutdown)."""
        from PySide6.QtCore import QCoreApplication

        deadline = time.monotonic() + timeout_ms / 1000.0
        while self.busy and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)
