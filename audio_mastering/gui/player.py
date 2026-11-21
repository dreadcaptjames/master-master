"""Qt wrapper around the playback engine and output device."""

from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from ..audition import AudioEngine, OutputDevice, PlaybackDevice, choose_device

ORIGINAL = "Original"


class PlayerController(QObject):
    position_changed = Signal(float)
    state_changed = Signal(bool)
    sources_changed = Signal()
    source_changed = Signal(str)
    master_changed = Signal(str)
    devices_changed = Signal()
    message = Signal(str)

    def __init__(self, parent=None, open_device: bool = True):
        super().__init__(parent)
        self.engine = AudioEngine()
        self.device = PlaybackDevice(self.engine)
        self.devices: list[OutputDevice] = []
        self.master_label: Optional[str] = None
        self._open_device = open_device
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._was_playing = False
        self.preferred_device = ""

    # ------------------------------------------------------------ sources
    def set_sources(self, original: Optional[np.ndarray], sample_rate: int, masters: dict[str, np.ndarray],
                    loudness: dict[str, float], master_label: Optional[str] = None) -> None:
        sources = {}
        if original is not None:
            sources[ORIGINAL] = original
        sources.update(masters)
        previous = self.engine.active
        self.engine.set_sources(sources, sample_rate, loudness)
        if master_label in masters:
            self.master_label = master_label
        elif self.master_label not in masters:
            self.master_label = next(iter(masters), None)
        if previous in sources:
            self.engine.active = previous
        elif self.master_label and previous not in (None, ORIGINAL):
            self.engine.active = self.master_label
        self.device.ensure_rate()
        self.sources_changed.emit()
        self.source_changed.emit(self.engine.active or "")
        self.position_changed.emit(self.engine.position_seconds)

    @property
    def has_audio(self) -> bool:
        return bool(self.engine.sources)

    @property
    def master_labels(self) -> list[str]:
        return [k for k in self.engine.sources if k != ORIGINAL]

    def select_source(self, key: str) -> None:
        if key != ORIGINAL and key in self.engine.sources:
            self.master_label = key
            self.master_changed.emit(key)
        self.engine.select(key)
        self.source_changed.emit(self.engine.active or "")

    def select_master(self, label: str) -> None:
        """Choose which master the 'Master' side of A/B plays."""
        if label not in self.engine.sources:
            return
        self.master_label = label
        self.master_changed.emit(label)
        if self.engine.active != ORIGINAL:
            self.engine.select(label)
            self.source_changed.emit(label)

    def show_original(self, original: bool) -> None:
        if original:
            self.select_source(ORIGINAL)
        elif self.master_label:
            self.select_source(self.master_label)

    # ------------------------------------------------------------ transport
    def _ensure_device(self) -> bool:
        if not self._open_device:
            return True
        if self.device.is_open:
            return True
        if not self.devices:
            self.refresh_devices()
        target = choose_device(self.devices, self.preferred_device)
        if not self.device.open(target if target and target.device_id is not None else None):
            self.message.emit(self.device.error)
            return False
        return True

    def play(self) -> None:
        if not self.has_audio:
            return
        if self._ensure_device():
            self.engine.play()
            self._timer.start()
            self.state_changed.emit(True)

    def pause(self) -> None:
        self.engine.pause()
        self.state_changed.emit(False)
        self.position_changed.emit(self.engine.position_seconds)

    def toggle(self) -> None:
        if self.engine.playing:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self.engine.stop()
        self.state_changed.emit(False)
        self.position_changed.emit(0.0)

    def seek(self, seconds: float) -> None:
        self.engine.seek(seconds)
        self.position_changed.emit(self.engine.position_seconds)

    def set_loudness_matched(self, enabled: bool) -> None:
        self.engine.set_loudness_matched(enabled)
        self.sources_changed.emit()

    def _tick(self) -> None:
        self.position_changed.emit(self.engine.position_seconds)
        playing = self.engine.playing
        if playing != self._was_playing:
            self.state_changed.emit(playing)
        self._was_playing = playing
        if not playing:
            self._timer.stop()

    # ------------------------------------------------------------ devices
    def refresh_devices(self) -> list[OutputDevice]:
        self.devices = self.device.list_devices()
        self.devices_changed.emit()
        return self.devices

    def set_device(self, name: str) -> bool:
        """Switch output device keeping the playback position."""
        self.preferred_device = name
        if not self._open_device:
            return True
        playing = self.engine.playing
        self.engine.pause()
        target = choose_device(self.devices or self.refresh_devices(), name)
        ok = self.device.open(target if target and target.device_id is not None else None)
        if not ok:
            self.message.emit(self.device.error)
        elif playing:
            self.engine.play()
            self._timer.start()
        return ok

    def shutdown(self) -> None:
        self._timer.stop()
        self.engine.pause()
        self.device.close()
