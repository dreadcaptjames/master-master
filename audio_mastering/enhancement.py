"""Optional, subtle harmonic enhancement (only when explicitly enabled)."""

from __future__ import annotations

import numpy as np
from scipy import signal

from .filters import apply_sos_zero_phase, butter_lowpass

MAX_DRIVE = 2.5
MAX_MIX = 0.35


def harmonic_enhance(x: np.ndarray, sr: int, amount: float, split_hz: float = 150.0,
                     chunk: int = 1 << 18) -> np.ndarray:
    """Parallel soft saturation of content above ``split_hz``.

    ``amount`` 0-1 maps to drive and blend. Saturation runs at 2x sample rate
    to limit aliasing. At low amounts added harmonics are 30-40 dB below the
    programme.
    """
    amount = float(np.clip(amount, 0.0, 1.0))
    x = np.asarray(x, dtype=np.float64)
    if amount <= 0:
        return x
    low = apply_sos_zero_phase(butter_lowpass(split_hz, sr, 2), x)
    high = x - low
    drive = 1.0 + (MAX_DRIVE - 1.0) * amount
    mix = MAX_MIX * amount
    out = np.empty_like(high)
    n = high.shape[0]
    pad = 128
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        a, b = max(0, s - pad), min(n, e + pad)
        up = signal.resample_poly(high[a:b], 2, 1, axis=0)
        sat = np.tanh(drive * up) / drive
        down = signal.resample_poly(sat, 1, 2, axis=0)
        out[s:e] = down[s - a: s - a + (e - s)]
    return low + high + mix * (out - high)
