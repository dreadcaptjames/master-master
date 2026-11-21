"""Stereo-linked, oversampled, lookahead true-peak limiter and loudness search.

Detection uses a 4x oversampled true-peak envelope, so inter-sample peaks
are controlled. The gain curve is computed offline:

1. required gain reduction per sample from the true-peak envelope,
2. a lookahead hold (running maximum) so reduction starts before a peak,
3. program-dependent release: a fast linear recovery combined with a slow
   one-pole component that only builds up during sustained limiting,
4. a moving-average attack ramp over the lookahead window.

Because the hold covers the whole averaging window, the smoothed reduction
is never smaller than the required reduction at any sample.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy import signal
from scipy.ndimage import maximum_filter1d

from . import loudness
from .filters import db, frame_reduce, true_peak_envelope
from .jobs import Progress, null_progress

GR_PERCENTILE = 99.5


@dataclass
class LimiterSettings:
    ceiling_dbtp: float = -1.0
    lookahead_ms: float = 1.5
    fast_release_db_per_s: float = 60.0
    slow_release_ms: float = 250.0
    safety_margin_db: float = 0.1

    def to_dict(self) -> dict:
        return {k: round(v, 3) for k, v in self.__dict__.items()}


@dataclass
class LimiterResult:
    audio: np.ndarray
    input_gain_db: float
    gr_db: np.ndarray            # 10 ms display series (max per frame)
    gr_peak_db: float
    gr_percentile_db: float
    gr_mean_active_db: float
    achieved_lufs: float
    achieved_true_peak: float
    target_lufs: float
    target_reached: bool
    constrained_by: str
    passes: int
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "input_gain_db": round(self.input_gain_db, 2),
            "gain_reduction_peak_db": round(self.gr_peak_db, 2),
            f"gain_reduction_p{GR_PERCENTILE:g}_db": round(self.gr_percentile_db, 2),
            "gain_reduction_mean_active_db": round(self.gr_mean_active_db, 2),
            "achieved_lufs": round(self.achieved_lufs, 2),
            "achieved_true_peak_dbtp": round(self.achieved_true_peak, 2),
            "target_lufs": round(self.target_lufs, 2),
            "target_reached": self.target_reached,
            "constrained_by": self.constrained_by,
            "safety_passes": self.passes,
            "notes": list(self.notes),
        }


class LimiterModel:
    """Precomputed detection data allowing fast evaluation for any input gain."""

    def __init__(self, x: np.ndarray, sr: int, settings: LimiterSettings):
        self.x = np.asarray(x, dtype=np.float64)
        self.sr = sr
        self.settings = settings
        self.n = self.x.shape[0]
        self.look = max(1, int(round(settings.lookahead_ms / 1000.0 * sr)))
        env = true_peak_envelope(self.x)
        env_db = db(env, -200.0).astype(np.float32)
        # Running maximum over [t, t + look) : hold ahead of peaks.
        self.hold_db = maximum_filter1d(env_db, size=self.look, origin=-(self.look // 2), mode="nearest")
        self.kpower = loudness.kweighted_power(self.x, sr).astype(np.float32)
        self.active = frame_reduce(np.mean(self.x ** 2, axis=1), int(sr * 0.01), np.mean) > 1e-7
        self.internal_ceiling = settings.ceiling_dbtp - settings.safety_margin_db
        # Coarse (decimated) copies used only to search the input gain quickly.
        d = self.COARSE
        self.c_hold_db = frame_reduce(self.hold_db, d, np.max)
        self.c_kpower = np.repeat(frame_reduce(self.kpower, d, np.mean), 1)
        self.c_sr = sr / d

    COARSE = 8

    def _curve(self, hold_db: np.ndarray, gain_db: float, rate: float, look: int) -> np.ndarray:
        """Gain-reduction curve (dB). Uses float32 working arrays to bound memory on long files."""
        n = len(hold_db)
        h = np.maximum(np.float32(0.0), hold_db + np.float32(gain_db - self.internal_ceiling)).astype(np.float32)
        ramp = np.arange(n, dtype=np.float64) * (self.settings.fast_release_db_per_s / rate)
        fast = (np.maximum.accumulate(h + ramp) - ramp).astype(np.float32)
        del ramp
        k = math.exp(-1.0 / (self.settings.slow_release_ms / 1000.0 * rate))
        slow = signal.lfilter([1 - k], [1, -k], h).astype(np.float32)
        r = np.maximum(fast, slow)
        np.maximum(r, h, out=r)
        del fast, slow, h
        # Moving average over the trailing lookahead window (attack ramp).
        c = np.empty(n + 1, dtype=np.float64)
        c[0] = 0.0
        np.cumsum(r, out=c[1:])
        out = np.empty(n, dtype=np.float32)
        m = min(look, n)
        out[:m] = c[1:m + 1] / np.arange(1, m + 1)
        if n > m:
            out[m:] = (c[m + 1:] - c[1:n - m + 1]) / look
        return out

    def gain_reduction(self, gain_db: float) -> np.ndarray:
        return self._curve(self.hold_db, gain_db, self.sr, self.look)

    def coarse_gain_reduction(self, gain_db: float) -> np.ndarray:
        return self._curve(self.c_hold_db, gain_db, self.c_sr, max(1, int(math.ceil(self.look / self.COARSE))))

    def coarse_statistics(self, gain_db: float) -> tuple[float, float]:
        gr = self.coarse_gain_reduction(gain_db)
        frames = frame_reduce(gr, max(1, int(self.c_sr * 0.01)), np.max)
        m = min(len(frames), len(self.active))
        pool = frames[:m][self.active[:m]] if self.active[:m].any() else frames
        g2 = 10 ** ((gain_db - gr) / 10.0)
        est = loudness.integrated_from_power(self.c_kpower[: len(g2)] * g2, int(round(self.c_sr)))
        return est, float(np.percentile(pool, GR_PERCENTILE)) if len(pool) else 0.0

    def gr_statistics(self, gr: np.ndarray) -> tuple[float, float, float, np.ndarray]:
        frames = frame_reduce(gr, int(self.sr * 0.01), np.max)
        act = self.active[: len(frames)]
        pool = frames[act] if act.any() else frames
        return (float(frames.max()) if len(frames) else 0.0,
                float(np.percentile(pool, GR_PERCENTILE)) if len(pool) else 0.0,
                float(pool.mean()) if len(pool) else 0.0, frames)

    def estimate_lufs(self, gain_db: float, gr: np.ndarray) -> float:
        g2 = 10 ** ((gain_db - gr) / 10.0)
        return loudness.integrated_from_power(self.kpower * g2, self.sr)

    def render(self, gain_db: float) -> tuple[np.ndarray, np.ndarray]:
        gr = self.gain_reduction(gain_db)
        gain = np.power(10.0, (gain_db - gr.astype(np.float64)) / 20.0)
        return self.x * gain[:, None], gr


def limit_to_target(x: np.ndarray, sr: int, target_lufs: float, max_gr_db: float,
                    settings: LimiterSettings | None = None, progress: Progress | None = None) -> LimiterResult:
    """Find the input gain that reaches ``target_lufs`` without exceeding the
    permitted limiter gain reduction, then render and verify the true peak.

    If the target would need more than ``max_gr_db`` (at the
    ``GR_PERCENTILE`` percentile), the target is deliberately missed.
    """
    settings = settings or LimiterSettings()
    progress = progress or null_progress()
    progress.update(0.0, "Preparing true-peak limiter")
    model = LimiterModel(x, sr, settings)
    in_lufs = loudness.integrated_from_power(model.kpower, sr)
    notes = []
    if in_lufs <= loudness.SILENCE_LUFS + 1:
        out = model.x.copy()
        return LimiterResult(out, 0.0, np.zeros(1), 0.0, 0.0, 0.0, in_lufs, float(db(np.abs(out).max())),
                             target_lufs, False, "silence", 0, ["Input is silent."])

    # 1. Gain needed for the target (bisection on the estimated loudness)
    base = target_lufs - in_lufs
    lo, hi = base - 6.0, base + 24.0
    for i in range(18):
        progress.update(0.05 + 0.4 * i / 18, "Searching limiter input gain")
        mid = 0.5 * (lo + hi)
        est, _ = model.coarse_statistics(mid)
        if est < target_lufs:
            lo = mid
        else:
            hi = mid
        if hi - lo < 0.02:
            break
    g_target = 0.5 * (lo + hi)
    _, needed_gr = model.coarse_statistics(g_target)
    constrained = "target"
    g = g_target
    if needed_gr > max_gr_db + 0.05:
        # 2. Highest gain that respects the permitted gain reduction
        lo2, hi2 = base - 40.0, g_target
        for i in range(20):
            progress.update(0.45 + 0.25 * i / 20, "Respecting maximum limiter reduction")
            mid = 0.5 * (lo2 + hi2)
            if model.coarse_statistics(mid)[1] > max_gr_db:
                hi2 = mid
            else:
                lo2 = mid
            if hi2 - lo2 < 0.02:
                break
        g = lo2
        constrained = "max_gain_reduction"
        notes.append(f"Target {target_lufs:.1f} LUFS would need about {needed_gr:.1f} dB of limiting; "
                     f"limited to {max_gr_db:.1f} dB so the target is not fully reached.")

    # 3. Exact render and loudness correction (the estimate ignores filter memory)
    progress.update(0.72, "Rendering limiter")
    out, gr = model.render(g)
    achieved = loudness.integrated_loudness(out, sr)
    if constrained == "target" and abs(achieved - target_lufs) > 0.2:
        g2 = g + (target_lufs - achieved)
        if model.coarse_statistics(g2)[1] <= max_gr_db + 0.05:
            g = g2
            out, gr = model.render(g)
            achieved = loudness.integrated_loudness(out, sr)

    # 4. True-peak verification with residual passes
    progress.update(0.85, "Verifying true peak")
    passes = 0
    tp = float(db(true_peak_envelope(out).max()))
    while tp > settings.ceiling_dbtp - 0.02 and passes < 3:
        passes += 1
        residual = LimiterSettings(ceiling_dbtp=settings.ceiling_dbtp, lookahead_ms=settings.lookahead_ms,
                                   fast_release_db_per_s=settings.fast_release_db_per_s * 2,
                                   slow_release_ms=settings.slow_release_ms,
                                   safety_margin_db=settings.safety_margin_db + 0.1 * passes)
        fix = LimiterModel(out, sr, residual)
        out, extra = fix.render(0.0)
        gr = gr + extra
        tp = float(db(true_peak_envelope(out).max()))
    if passes:
        notes.append(f"{passes} additional true-peak safety pass(es) applied.")
        achieved = loudness.integrated_loudness(out, sr)

    peak, pct, mean, frames = model.gr_statistics(gr)
    reached = abs(achieved - target_lufs) <= 0.5 or (achieved > target_lufs)
    if constrained != "target":
        reached = abs(achieved - target_lufs) <= 0.5
    progress.update(1.0, "Limiter complete")
    return LimiterResult(out, g, frames, peak, pct, mean, achieved, tp, target_lufs, bool(reached),
                         constrained, passes, notes)
