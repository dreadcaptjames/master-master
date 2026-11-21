"""Mid/side utilities and low-frequency stereo stabilisation."""

from __future__ import annotations

import numpy as np

from .filters import apply_sos_zero_phase, butter_lowpass


def to_mid_side(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return 0.5 * (x[:, 0] + x[:, 1]), 0.5 * (x[:, 0] - x[:, 1])


def from_mid_side(mid: np.ndarray, side: np.ndarray) -> np.ndarray:
    return np.stack([mid + side, mid - side], axis=1)


def stabilize_low_frequencies(x: np.ndarray, sr: int, cutoff_hz: float = 100.0, amount: float = 0.6) -> np.ndarray:
    """Reduce side-channel energy below ``cutoff_hz`` by ``amount`` (0-1).

    Mid content and everything above the cutoff are untouched; the side
    low-pass is zero-phase so the subtraction does not shift phase.
    """
    amount = float(np.clip(amount, 0.0, 1.0))
    if amount <= 0:
        return x
    mid, side = to_mid_side(np.asarray(x, dtype=np.float64))
    side_lf = apply_sos_zero_phase(butter_lowpass(cutoff_hz, sr, 2), side)
    return from_mid_side(mid, side - amount * side_lf)
