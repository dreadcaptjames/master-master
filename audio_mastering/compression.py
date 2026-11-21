"""Feed-forward broadband and multiband compression with transparent defaults."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .filters import frame_reduce, power_db, split_bands

CONTROL_RATE_HZ = 2000.0


@dataclass
class CompressorSettings:
    threshold_db: float
    ratio: float
    attack_ms: float = 30.0
    release_ms: float = 200.0
    knee_db: float = 6.0
    max_gr_db: float = 6.0
    rms_window_ms: float = 10.0

    def to_dict(self) -> dict:
        return {k: round(v, 2) for k, v in self.__dict__.items()}


def static_curve(level_db: np.ndarray, threshold: float, ratio: float, knee: float) -> np.ndarray:
    """Gain reduction (positive dB) for a soft-knee downward compressor."""
    level_db = np.asarray(level_db, dtype=np.float64)
    slope = 1.0 - 1.0 / ratio
    over = level_db - threshold
    gr = np.zeros_like(level_db)
    if knee > 0:
        in_knee = np.abs(over) <= knee / 2
        gr[in_knee] = slope * (over[in_knee] + knee / 2) ** 2 / (2 * knee)
        above = over > knee / 2
    else:
        above = over > 0
    gr[above] = slope * over[above]
    return gr


def smooth_gain_reduction(target_gr: np.ndarray, step_s: float, attack_ms: float, release_ms: float) -> np.ndarray:
    """Attack/release ballistics applied to a gain-reduction curve (dB)."""
    att = math.exp(-step_s / max(attack_ms / 1000.0, 1e-6))
    rel = math.exp(-step_s / max(release_ms / 1000.0, 1e-6))
    values = target_gr.tolist()
    out = [0.0] * len(values)
    g = 0.0
    one_att, one_rel = 1.0 - att, 1.0 - rel
    for i, t in enumerate(values):
        if t > g:
            g = att * g + one_att * t
        else:
            g = rel * g + one_rel * t
        out[i] = g
    return np.asarray(out)


def compress(x: np.ndarray, sr: int, settings: CompressorSettings) -> tuple[np.ndarray, np.ndarray]:
    """Stereo-linked RMS compressor. Returns output and GR (dB) at 10 ms hop."""
    x = np.asarray(x, dtype=np.float64)
    hop = max(1, int(round(sr / CONTROL_RATE_HZ)))
    power = frame_reduce(np.mean(x * x, axis=1), hop, np.mean)
    win = max(1, int(round(settings.rms_window_ms / 1000.0 * CONTROL_RATE_HZ)))
    rms = np.convolve(power, np.ones(win) / win, mode="full")[: len(power)]
    level = power_db(rms + 1e-20, -120.0) + 3.01  # sine-referenced RMS level
    target = np.minimum(static_curve(level, settings.threshold_db, settings.ratio, settings.knee_db),
                        settings.max_gr_db)
    gr = smooth_gain_reduction(target, hop / sr, settings.attack_ms, settings.release_ms)
    centres = np.arange(len(gr)) * hop + hop / 2
    gain = 10 ** (-np.interp(np.arange(x.shape[0]), centres, gr) / 20.0)
    y = x * gain[:, None]
    display = frame_reduce(gr, max(1, int(round(0.01 * CONTROL_RATE_HZ))), np.max)
    return y, display


def detector_levels(x: np.ndarray, sr: int, window_ms: float = 10.0) -> np.ndarray:
    """Detector level distribution used to place thresholds (dB, sine-referenced)."""
    hop = max(1, int(round(sr / CONTROL_RATE_HZ)))
    power = frame_reduce(np.mean(np.asarray(x, dtype=np.float64) ** 2, axis=1), hop, np.mean)
    win = max(1, int(round(window_ms / 1000.0 * CONTROL_RATE_HZ)))
    rms = np.convolve(power, np.ones(win) / win, mode="full")[: len(power)]
    return power_db(rms + 1e-20, -120.0) + 3.01


@dataclass
class BandSettings:
    name: str
    low_hz: float
    high_hz: float
    compressor: CompressorSettings | None

    def to_dict(self) -> dict:
        return {"name": self.name, "range_hz": [round(self.low_hz), round(self.high_hz)],
                "compressor": self.compressor.to_dict() if self.compressor else "bypassed"}


def multiband_compress(x: np.ndarray, sr: int, crossovers: list[float],
                       band_settings: list[CompressorSettings | None]) -> tuple[np.ndarray, list[np.ndarray]]:
    """Compress selected bands of a perfectly reconstructing band split."""
    bands = split_bands(x, crossovers, sr)
    out = np.zeros_like(bands[0])
    grs = []
    for band, cfg in zip(bands, band_settings):
        if cfg is None:
            out += band
            grs.append(np.zeros(max(1, int(x.shape[0] / sr * 100))))
        else:
            y, gr = compress(band, sr, cfg)
            out += y
            grs.append(gr)
    return out, grs
