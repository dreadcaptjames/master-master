"""ITU-R BS.1770-4 / EBU R128 loudness measurement.

Integrated loudness uses the standard 400 ms blocks with 75 % overlap,
absolute gate at -70 LUFS and relative gate at -10 LU. The loudness range
(LRA) follows EBU Tech 3342 (3 s short-term blocks, -20 LU relative gate,
10th to 95th percentile).
"""

from __future__ import annotations

import numpy as np

from .filters import k_weight

ABS_GATE = -70.0
REL_GATE = -10.0
LRA_REL_GATE = -20.0
SILENCE_LUFS = -120.0


def _block_powers(kw_power: np.ndarray, sr: int, window_s: float, hop_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Mean channel-summed K-weighted power per block (vectorised with cumsum)."""
    win = int(round(window_s * sr))
    hop = int(round(hop_s * sr))
    n = kw_power.shape[0]
    if n < win:
        return np.array([kw_power.mean() if n else 0.0]), np.array([0.0])
    csum = np.concatenate([[0.0], np.cumsum(kw_power, dtype=np.float64)])
    starts = np.arange(0, n - win + 1, hop)
    powers = (csum[starts + win] - csum[starts]) / win
    return np.maximum(powers, 0.0), starts / float(sr)


def power_to_lufs(power):
    power = np.asarray(power, dtype=np.float64)
    with np.errstate(divide="ignore"):
        out = -0.691 + 10 * np.log10(power)
    return np.where(power > 0, out, SILENCE_LUFS)


def kweighted_power(x: np.ndarray, sr: int) -> np.ndarray:
    """Channel-summed K-weighted instantaneous power (channel weights 1.0)."""
    y = k_weight(x, sr)
    if y.ndim == 1:
        return y * y
    return np.sum(y * y, axis=1)


def integrated_from_power(kw_power: np.ndarray, sr: int) -> float:
    powers, _ = _block_powers(kw_power, sr, 0.4, 0.1)
    return integrated_from_block_powers(powers)


def integrated_from_block_powers(powers: np.ndarray) -> float:
    lufs = power_to_lufs(powers)
    gated = powers[lufs > ABS_GATE]
    if gated.size == 0:
        return SILENCE_LUFS
    rel_threshold = power_to_lufs(gated.mean()) + REL_GATE
    gated = powers[(lufs > ABS_GATE) & (lufs > rel_threshold)]
    if gated.size == 0:
        return SILENCE_LUFS
    return float(power_to_lufs(gated.mean()))


def integrated_loudness(x: np.ndarray, sr: int) -> float:
    return integrated_from_power(kweighted_power(x, sr), sr)


def momentary_series(kw_power: np.ndarray, sr: int, hop_s: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
    p, t = _block_powers(kw_power, sr, 0.4, hop_s)
    return power_to_lufs(p), t


def short_term_series(kw_power: np.ndarray, sr: int, hop_s: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
    p, t = _block_powers(kw_power, sr, 3.0, hop_s)
    return power_to_lufs(p), t


def loudness_range(short_term_lufs: np.ndarray) -> float:
    st = np.asarray(short_term_lufs)
    st = st[st > ABS_GATE]
    if st.size < 2:
        return 0.0
    power = 10 ** ((st + 0.691) / 10.0)
    rel = power_to_lufs(power.mean()) + LRA_REL_GATE
    st = st[st > rel]
    if st.size < 2:
        return 0.0
    return float(np.percentile(st, 95) - np.percentile(st, 10))


def measure(x: np.ndarray, sr: int) -> dict:
    """Integrated loudness, LRA and loudness extremes in one pass."""
    p = kweighted_power(x, sr)
    integrated = integrated_from_power(p, sr)
    st, _ = short_term_series(p, sr, 0.1)
    mom, _ = momentary_series(p, sr, 0.1)
    return {
        "integrated_lufs": integrated,
        "loudness_range_lu": loudness_range(st),
        "max_short_term_lufs": float(st.max()) if st.size else SILENCE_LUFS,
        "max_momentary_lufs": float(mom.max()) if mom.size else SILENCE_LUFS,
    }
