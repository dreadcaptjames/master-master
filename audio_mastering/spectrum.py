"""Real-time spectrum analysis for display (about 40 logarithmic bands)."""

from __future__ import annotations

import math

import numpy as np


def band_edges(n_bands: int = 40, f_lo: float = 20.0, f_hi: float = 20000.0) -> np.ndarray:
    return f_lo * (f_hi / f_lo) ** (np.arange(n_bands + 1) / n_bands)


class SpectrumAnalyzer:
    """FFT magnitude grouped into log-spaced bands, with smoothing and peak hold."""

    def __init__(self, sample_rate: int, n_bands: int = 40, fft_size: int = 4096,
                 floor_db: float = -90.0, peak_hold_s: float = 1.0, fall_db_per_s: float = 30.0):
        self.n_bands = n_bands
        self.fft_size = fft_size
        self.floor_db = floor_db
        self.peak_hold_s = peak_hold_s
        self.fall_db_per_s = fall_db_per_s
        self.set_sample_rate(sample_rate)

    def set_sample_rate(self, sr: int) -> None:
        self.sample_rate = int(sr)
        self.window = np.hanning(self.fft_size).astype(np.float64)
        self.window_gain = float(self.window.sum() / 2.0)
        freqs = np.fft.rfftfreq(self.fft_size, 1.0 / self.sample_rate)
        edges = band_edges(self.n_bands, 20.0, min(20000.0, 0.48 * self.sample_rate))
        self.edges = edges
        self.centres = np.sqrt(edges[:-1] * edges[1:])
        self._bins = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            idx = np.flatnonzero((freqs >= lo) & (freqs < hi))
            if idx.size == 0:  # narrow low bands: use the nearest bin
                idx = np.array([int(np.argmin(np.abs(freqs - math.sqrt(lo * hi))))])
            self._bins.append(idx)
        self.levels = np.full(self.n_bands, self.floor_db)
        self.peaks = np.full(self.n_bands, self.floor_db)
        self._peak_age = np.zeros(self.n_bands)

    def analyze(self, block: np.ndarray) -> np.ndarray:
        """Band levels (dBFS, sine-referenced) of a block of samples."""
        x = np.asarray(block, dtype=np.float64)
        if x.ndim == 2:
            x = x.mean(axis=1)
        if len(x) < self.fft_size:
            x = np.pad(x, (0, self.fft_size - len(x)))
        x = x[-self.fft_size:]
        mag = np.abs(np.fft.rfft(x * self.window)) / self.window_gain
        power = mag ** 2
        out = np.empty(self.n_bands)
        for i, idx in enumerate(self._bins):
            out[i] = 10 * math.log10(max(power[idx].sum(), 1e-12))
        return np.maximum(out, self.floor_db)

    def update(self, block: np.ndarray, dt: float, smoothing: float = 0.55) -> tuple[np.ndarray, np.ndarray]:
        """Smoothed levels and peak-hold values after a new block."""
        new = self.analyze(block)
        rising = new > self.levels
        fall = self.levels - self.fall_db_per_s * 2 * dt
        self.levels = np.where(rising, smoothing * new + (1 - smoothing) * self.levels, np.maximum(new, fall))
        self._peak_age += dt
        higher = self.levels >= self.peaks
        self.peaks = np.where(higher, self.levels, self.peaks)
        self._peak_age[higher] = 0.0
        decay = self._peak_age > self.peak_hold_s
        self.peaks[decay] = np.maximum(self.levels[decay], self.peaks[decay] - self.fall_db_per_s * dt)
        return self.levels.copy(), self.peaks.copy()

    def reset(self) -> None:
        self.levels[:] = self.floor_db
        self.peaks[:] = self.floor_db
        self._peak_age[:] = 0.0
