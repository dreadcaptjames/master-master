"""Progress reporting and cooperative cancellation for long-running work."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Optional


class CancelledError(Exception):
    """Raised when a job is cancelled by the user."""


class CancelToken:
    """Thread-safe cancellation flag checked by processing code."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise CancelledError("Operation cancelled by user")


ProgressCallback = Callable[[float, str], None]


@dataclass
class Progress:
    """Maps the progress of a sub-task onto a range of a parent task.

    ``fraction`` values passed to :meth:`update` are in ``[0, 1]`` relative to
    this sub-task and are re-scaled into ``[start, end]`` of the parent.
    """

    callback: Optional[ProgressCallback] = None
    start: float = 0.0
    end: float = 1.0
    cancel: Optional[CancelToken] = None

    def update(self, fraction: float, message: str = "") -> None:
        if self.cancel is not None:
            self.cancel.check()
        if self.callback is not None:
            fraction = min(1.0, max(0.0, float(fraction)))
            self.callback(self.start + (self.end - self.start) * fraction, message)

    def sub(self, start: float, end: float) -> "Progress":
        span = self.end - self.start
        return Progress(self.callback, self.start + span * start, self.start + span * end, self.cancel)

    def check(self) -> None:
        if self.cancel is not None:
            self.cancel.check()


def null_progress() -> Progress:
    return Progress()
