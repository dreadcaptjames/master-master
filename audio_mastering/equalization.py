"""Static, reference-based, tonal-character and dynamic equalisation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy import signal

from . import filters
from .analysis import REGIONS, THRESHOLDS, region_deviation, spectral_profile
from .filters import apply_fir, apply_sos, design_minimum_phase_fir, power_db

# Region centres used as control points for broad curve EQ (geometric means).
REGION_CENTRES = {name: math.sqrt(lo * min(hi, 16000.0)) for name, lo, hi in REGIONS}

TONAL_MAX_CORRECTION_DB = 1.5
REFERENCE_MAX_CORRECTION_DB = 3.0

# Tonal-character limits (spec: HF within 1.5 dB, LF within 0.5 dB at maximum)
CHARACTER_HF_DB = 1.5
CHARACTER_LF_DB = 0.5
CHARACTER_HF_FREQ = 7000.0
CHARACTER_LF_FREQ = 120.0


@dataclass
class CurveEQ:
    """Broad EQ defined by gains at control frequencies (dB)."""

    points: dict[float, float] = field(default_factory=dict)

    @property
    def is_neutral(self) -> bool:
        return all(abs(v) < 0.05 for v in self.points.values())

    def max_abs_gain(self) -> float:
        return max((abs(v) for v in self.points.values()), default=0.0)

    def control_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        freqs = sorted(self.points)
        gains = [self.points[f] for f in freqs]
        # anchor the ends so the curve is held flat beyond the control range
        return np.array([10.0] + freqs + [24000.0]), np.array([gains[0]] + gains + [gains[-1]])

    def design(self, sr: int, ntaps: int = 4096) -> np.ndarray:
        f, g = self.control_arrays()
        return design_minimum_phase_fir(f, g, sr, ntaps)

    def apply(self, x: np.ndarray, sr: int) -> np.ndarray:
        if self.is_neutral:
            return x
        return apply_fir(self.design(sr), x)

    def scaled(self, factor: float) -> "CurveEQ":
        return CurveEQ({f: g * factor for f, g in self.points.items()})

    def to_dict(self) -> dict:
        return {f"{f:.0f} Hz": round(g, 2) for f, g in sorted(self.points.items())}


def plan_tonal_correction(region_dev: dict[str, float], tolerance: float = THRESHOLDS["tonal_tolerance_db"],
                          max_db: float = TONAL_MAX_CORRECTION_DB) -> tuple[CurveEQ, dict]:
    """Broad corrections only for regions outside the tolerance corridor.

    Correction is half of the excess beyond 1 dB inside the corridor, bounded
    to +-``max_db``. Regions within tolerance receive no change.
    """
    points: dict[float, float] = {}
    reasons = {}
    for name, dev in region_dev.items():
        if name == "Sub":
            continue  # handled by subsonic filtering, never boosted
        centre = REGION_CENTRES[name]
        if abs(dev) > tolerance:
            amount = min(max_db, 0.5 * (abs(dev) - 1.0))
            points[centre] = -math.copysign(amount, dev)
            reasons[name] = f"{dev:+.1f} dB from tonal model -> {points[centre]:+.1f} dB"
        else:
            points[centre] = 0.0
    return CurveEQ(points), reasons


def plan_reference_match(source: np.ndarray, reference: np.ndarray, sr: int, ref_sr: int,
                         influence: float, max_db: float = REFERENCE_MAX_CORRECTION_DB) -> tuple[CurveEQ, dict]:
    """Bounded broad adjustment of the source's relative spectrum toward a reference.

    Both spectra are normalised to their own total energy, so only the
    relative tonal balance is compared (not loudness). The difference per
    region is limited to +-``max_db`` and scaled by ``influence`` (0-1).
    """
    src = spectral_profile(source, sr)
    ref = spectral_profile(reference, ref_sr)
    diffs = {}
    points = {}
    for name, _, _ in REGIONS:
        if name == "Sub":
            continue
        d = ref["regions"][name] - src["regions"][name]
        d = float(np.clip(d, -max_db, max_db))
        diffs[name] = round(d, 2)
        points[REGION_CENTRES[name]] = d * float(np.clip(influence, 0.0, 1.0))
    # keep overall level unchanged: remove the energy-weighted mean gain
    weights = np.array([10 ** (src["regions"][n] / 10) for n, _, _ in REGIONS if n != "Sub"])
    gains = np.array(list(points.values()))
    offset = float(np.sum(weights * gains) / max(np.sum(weights), 1e-12))
    points = {f: g - offset for f, g in points.items()}
    return CurveEQ(points), {"region_difference_db": diffs, "level_offset_removed_db": round(offset, 2)}


def tonal_character_sos(amount: float, sr: int) -> np.ndarray | None:
    """Shelving EQ for the Warmer (-1) <-> Brighter (+1) control.

    Returns ``None`` (true bypass) at the neutral position.
    """
    amount = float(np.clip(amount, -1.0, 1.0))
    if abs(amount) < 1e-6:
        return None
    if amount > 0:  # brighter: lift highs, slightly reduce low emphasis
        hf, lf = CHARACTER_HF_DB * amount, -CHARACTER_LF_DB * amount
    else:  # warmer: soften highs, slight low lift
        hf, lf = CHARACTER_HF_DB * amount, CHARACTER_LF_DB * (-amount)
    return np.vstack([filters.high_shelf(CHARACTER_HF_FREQ, hf, sr, 0.6),
                      filters.low_shelf(CHARACTER_LF_FREQ, lf, sr, 0.6)])


def apply_tonal_character(x: np.ndarray, sr: int, amount: float) -> np.ndarray:
    sos = tonal_character_sos(amount, sr)
    if sos is None:
        return x
    return apply_sos(sos, x)


# --------------------------------------------------------------------------- dynamic EQ


@dataclass
class DynamicBand:
    frequency_hz: float
    q: float
    threshold_db: float      # rise above the band's median level relative to broadband (dB)
    ratio: float
    max_cut_db: float
    attack_ms: float = 5.0
    release_ms: float = 120.0
    absolute_threshold_db: float = 0.0  # filled in during processing

    def to_dict(self) -> dict:
        return {k: round(v, 2) for k, v in self.__dict__.items()}


def dynamic_eq(x: np.ndarray, sr: int, bands: list[DynamicBand], progress=None) -> tuple[np.ndarray, list[np.ndarray], float]:
    """Frequency-selective, level-dependent cuts.

    For each band, the band-passed signal level is compared with the
    broadband level. When this relative level rises more than
    ``threshold_db`` above its median over the song, a cut ``(1-1/ratio)`` of the excess is applied
    using ``x + (g-1)*bandpass(x)`` (an exact peaking response with gain g
    at the band centre). Returns the output, per-band gain-reduction series
    (dB, 10 ms hop) and the hop length.
    """
    from .compression import smooth_gain_reduction

    y = np.asarray(x, dtype=np.float64).copy()
    hop = max(1, int(sr * 0.001))
    gr_series = []
    full_level = _level_db(np.mean(y ** 2, axis=1), hop, sr)
    for i, band in enumerate(bands):
        if progress is not None:
            progress.update(i / max(1, len(bands)), f"Dynamic EQ {band.frequency_hz:.0f} Hz")
        bp = apply_sos(filters.bandpass(band.frequency_hz, band.q, sr), y)
        band_level = _level_db(np.mean(bp ** 2, axis=1), hop, sr)
        rel = band_level - full_level
        active = band_level > -70
        median = float(np.median(rel[active])) if active.any() else 0.0
        band.absolute_threshold_db = median + band.threshold_db
        over = np.maximum(0.0, rel - band.absolute_threshold_db)
        target = np.minimum(over * (1 - 1 / band.ratio), band.max_cut_db)
        target[band_level < -70] = 0.0
        gr = smooth_gain_reduction(target, hop / sr, band.attack_ms, band.release_ms)
        gain = 10 ** (-np.interp(np.arange(y.shape[0]), np.arange(len(gr)) * hop + hop / 2, gr) / 20.0)
        y = y + (gain - 1.0)[:, None] * bp
        gr_series.append(_decimate_max(gr, int(round(0.01 * sr / hop))))
    return y, gr_series, 0.01


def _level_db(power: np.ndarray, hop: int, sr: int) -> np.ndarray:
    frames = filters.frame_reduce(power, hop, np.mean)
    win = max(1, int(round(0.01 * sr / hop)))  # 10 ms RMS window
    smooth = np.convolve(frames, np.ones(win) / win, mode="same")
    return power_db(smooth + 1e-20, -120.0)


def _decimate_max(x: np.ndarray, factor: int) -> np.ndarray:
    return filters.frame_reduce(np.asarray(x), max(1, factor), np.max)


def response_db(freqs: np.ndarray, sr: int, curve: CurveEQ | None = None, character: float = 0.0) -> np.ndarray:
    """Combined magnitude response of a curve EQ and tonal character (for display)."""
    out = np.zeros(len(freqs))
    if curve is not None and not curve.is_neutral:
        out += filters.fir_response_db(curve.design(sr), freqs, sr)
    sos = tonal_character_sos(character, sr)
    if sos is not None:
        out += filters.sos_response_db(sos, freqs, sr)
    return out


__all__ = ["CurveEQ", "DynamicBand", "plan_tonal_correction", "plan_reference_match", "tonal_character_sos",
           "apply_tonal_character", "dynamic_eq", "response_db", "region_deviation", "signal"]
