"""Synchronised A/B playback of the original and mastered versions.

:class:`AudioEngine` is pure, device-independent mixing logic (tested
without audio hardware). :class:`PlaybackDevice` drives it from a miniaudio
output device on a native audio thread, so playback never blocks the GUI.

All sources share one timeline. Switching source keeps the position and
uses an equal-gain crossfade (default 60 ms). Optional loudness matching
uses attenuation only: every source is turned down to the quietest one.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

log = logging.getLogger(__name__)

CROSSFADE_SECONDS = 0.060


class AudioEngine:
    def __init__(self, crossfade_s: float = CROSSFADE_SECONDS):
        self._lock = threading.RLock()
        self.sources: dict[str, np.ndarray] = {}
        self.loudness: dict[str, float] = {}
        self.sample_rate = 44100
        self.active: Optional[str] = None
        self.position = 0
        self.playing = False
        self.loudness_matched = True
        self.crossfade_s = crossfade_s
        self._fade_from: Optional[str] = None
        self._fade_pos = 0
        self._fade_len = 0
        self.on_finished: Optional[Callable[[], None]] = None

    # ----------------------------------------------------------------- sources
    def set_sources(self, sources: dict[str, np.ndarray], sample_rate: int, loudness: Optional[dict] = None,
                    keep_position: bool = True) -> None:
        with self._lock:
            pos = self.position if keep_position else 0
            self.sources = {k: np.ascontiguousarray(v, dtype=np.float32) for k, v in sources.items()}
            self.loudness = dict(loudness or {})
            self.sample_rate = int(sample_rate)
            if self.active not in self.sources:
                self.active = next(iter(self.sources), None)
            self.position = min(pos, self.length)
            self._fade_from = None

    @property
    def length(self) -> int:
        return max((len(v) for v in self.sources.values()), default=0)

    @property
    def duration(self) -> float:
        return self.length / float(self.sample_rate) if self.sample_rate else 0.0

    def gain_db(self, key: str) -> float:
        """Playback gain for a source (attenuation-only loudness matching)."""
        if not self.loudness_matched or key not in self.loudness:
            return 0.0
        values = [v for k, v in self.loudness.items() if k in self.sources and v is not None and v > -70]
        if not values:
            return 0.0
        return min(0.0, min(values) - self.loudness[key])

    def gain(self, key: str) -> float:
        return float(10 ** (self.gain_db(key) / 20.0))

    # ----------------------------------------------------------------- transport
    def play(self) -> None:
        with self._lock:
            if self.active is None:
                return
            if self.position >= self.length:
                self.position = 0
            self.playing = True

    def pause(self) -> None:
        with self._lock:
            self.playing = False

    def stop(self) -> None:
        with self._lock:
            self.playing = False
            self.position = 0
            self._fade_from = None

    def seek(self, seconds: float) -> None:
        with self._lock:
            self.position = int(min(max(0.0, seconds), self.duration) * self.sample_rate)

    @property
    def position_seconds(self) -> float:
        return self.position / float(self.sample_rate) if self.sample_rate else 0.0

    def select(self, key: str) -> None:
        """Switch the audible source without changing the playback position."""
        with self._lock:
            if key not in self.sources or key == self.active:
                return
            if self.playing and self.active is not None:
                self._fade_from = self.active
                self._fade_len = max(1, int(self.crossfade_s * self.sample_rate))
                self._fade_pos = 0
            self.active = key

    def set_loudness_matched(self, enabled: bool) -> None:
        with self._lock:
            self.loudness_matched = bool(enabled)

    # ----------------------------------------------------------------- rendering
    def _read(self, key: str, start: int, frames: int) -> np.ndarray:
        src = self.sources[key]
        out = np.zeros((frames, 2), dtype=np.float32)
        if start < len(src):
            chunk = src[start:start + frames]
            out[: len(chunk)] = chunk
        return out * self.gain(key)

    def render(self, frames: int) -> np.ndarray:
        """Produce the next ``frames`` of interleaved stereo output (float32)."""
        finished = False
        with self._lock:
            if not self.playing or self.active is None:
                return np.zeros((frames, 2), dtype=np.float32)
            out = self._read(self.active, self.position, frames)
            if self._fade_from is not None and self._fade_from in self.sources:
                old = self._read(self._fade_from, self.position, frames)
                idx = self._fade_pos + np.arange(frames)
                ramp = np.clip(idx / self._fade_len, 0.0, 1.0).astype(np.float32)[:, None]
                out = old * (1 - ramp) + out * ramp
                self._fade_pos += frames
                if self._fade_pos >= self._fade_len:
                    self._fade_from = None
            self.position += frames
            if self.position >= self.length:
                self.position = self.length
                self.playing = False
                finished = True
        if finished and self.on_finished:
            self.on_finished()
        return out

    def audible_block(self, frames: int, latency_frames: int = 0) -> Optional[np.ndarray]:
        """Samples near the playback position from the audible source (for meters)."""
        with self._lock:
            if self.active is None:
                return None
            start = max(0, self.position - latency_frames - frames // 2)
            return self._read(self.active, start, frames)


@dataclass
class OutputDevice:
    name: str
    device_id: object = None
    is_default: bool = False


def choose_device(devices: list[OutputDevice], preferred: str) -> Optional[OutputDevice]:
    """Pick the preferred device by name, else the system default, else the first."""
    if not devices:
        return None
    if preferred:
        for d in devices:
            if d.name == preferred:
                return d
    return next((d for d in devices if d.is_default), devices[0])


class PlaybackDevice:
    """miniaudio output stream that pulls audio from an :class:`AudioEngine`."""

    DEFAULT_NAME = "System default output"

    def __init__(self, engine: AudioEngine):
        self.engine = engine
        self._device = None
        self._opened_rate = 0
        self.current: Optional[OutputDevice] = None
        self.error: str = ""
        self.backend = ""

    @staticmethod
    def available() -> bool:
        try:
            import miniaudio  # noqa: F401

            return True
        except Exception:
            return False

    def list_devices(self) -> list[OutputDevice]:
        devices = [OutputDevice(self.DEFAULT_NAME, None, True)]
        try:
            import miniaudio

            enum = miniaudio.Devices()
            self.backend = str(enum.backend)
            for d in enum.get_playbacks():
                devices.append(OutputDevice(str(d.get("name", "Output")), d.get("id"), False))
        except Exception as exc:  # no audio system available
            self.error = f"Audio device enumeration failed: {exc}"
            log.warning(self.error)
        return devices

    def _generator(self):
        frames = yield b""
        while True:
            block = self.engine.render(int(frames))
            frames = yield block.astype(np.float32).tobytes()

    def open(self, device: Optional[OutputDevice] = None) -> bool:
        """(Re)open the output device; playback position is preserved."""
        self.close()
        try:
            import miniaudio

            dev_id = device.device_id if device is not None else None
            self._device = miniaudio.PlaybackDevice(output_format=miniaudio.SampleFormat.FLOAT32, nchannels=2,
                                                    sample_rate=self.engine.sample_rate, buffersize_msec=80,
                                                    device_id=dev_id, app_name="Audio Mastering")
            gen = self._generator()
            next(gen)
            self._device.start(gen)
            self._opened_rate = self.engine.sample_rate
            self.current = device or OutputDevice(self.DEFAULT_NAME, None, True)
            self.error = ""
            return True
        except Exception as exc:
            self._device = None
            self.error = f"Could not open audio output: {exc}"
            log.warning(self.error)
            return False

    def ensure_rate(self) -> None:
        if self._device is not None and self._opened_rate != self.engine.sample_rate:
            self.open(self.current)

    @property
    def is_open(self) -> bool:
        return self._device is not None

    def latency_frames(self) -> int:
        return int(0.08 * self.engine.sample_rate)

    def close(self) -> None:
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None
