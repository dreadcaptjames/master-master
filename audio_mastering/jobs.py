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


def available_memory_bytes() -> Optional[int]:
    """Best-effort estimate of currently available physical memory (None if unknown)."""
    import os
    import sys

    try:
        if sys.platform == "win32":
            import ctypes

            class MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            stat = MemStatus()
            stat.dwLength = ctypes.sizeof(MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullAvailPhys)
            return None
        if hasattr(os, "sysconf") and "SC_AVPHYS_PAGES" in os.sysconf_names:
            return int(os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
        if sys.platform == "darwin":
            import subprocess

            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                                       encoding="utf-8").stdout.strip())
            return total // 2
    except Exception:
        return None
    return None


def parallel_workers(frames: int, jobs: int, bytes_per_frame: float = 130.0) -> int:
    """How many renders may run at once without risking memory exhaustion."""
    import os

    cpus = os.cpu_count() or 1
    if cpus < 2 or jobs < 2:
        return 1
    avail = available_memory_bytes()
    per_job = max(1.0, frames * bytes_per_frame)
    by_memory = int((avail * 0.6) // per_job) if avail else 1
    return max(1, min(jobs, cpus, by_memory))


class ProgressAggregator:
    """Combines progress from parallel sub-tasks into one thread-safe report."""

    def __init__(self, parent: "Progress", count: int):
        self.parent = parent
        self.values = [0.0] * count
        self.messages = [""] * count
        self._lock = threading.Lock()

    def child(self, index: int) -> "Progress":
        def report(fraction: float, message: str) -> None:
            with self._lock:
                self.values[index] = fraction
                if message:
                    self.messages[index] = message
                total = sum(self.values) / len(self.values)
                msg = message
            self.parent.update(total, msg)

        return Progress(report, 0.0, 1.0, self.parent.cancel)
