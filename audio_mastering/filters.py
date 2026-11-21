"""Filter design and low-level DSP helpers shared by the processing modules.

All IIR filters are returned as second-order sections (SOS) for numerical
robustness. Biquad formulas follow the RBJ Audio EQ Cookbook.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from scipy import signal

# --------------------------------------------------------------------------- biquads


def _sos_from_ba(b: np.ndarray, a: np.ndarray) -> np.ndarray:
    b = np.asarray(b, dtype=float) / a[0]
    a = np.asarray(a, dtype=float) / a[0]
    return np.concatenate([b, a])[None, :]


def peaking(fc: float, gain_db: float, q: float, sr: int) -> np.ndarray:
    a_lin = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * min(fc, 0.49 * sr) / sr
    alpha = math.sin(w0) / (2 * q)
    cw = math.cos(w0)
    b = [1 + alpha * a_lin, -2 * cw, 1 - alpha * a_lin]
    a = [1 + alpha / a_lin, -2 * cw, 1 - alpha / a_lin]
    return _sos_from_ba(np.array(b), np.array(a))


def low_shelf(fc: float, gain_db: float, sr: int, slope: float = 0.7) -> np.ndarray:
    a_lin = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * min(fc, 0.49 * sr) / sr
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / 2 * math.sqrt((a_lin + 1 / a_lin) * (1 / slope - 1) + 2)
    sq = 2 * math.sqrt(a_lin) * alpha
    b = [a_lin * ((a_lin + 1) - (a_lin - 1) * cw + sq),
         2 * a_lin * ((a_lin - 1) - (a_lin + 1) * cw),
         a_lin * ((a_lin + 1) - (a_lin - 1) * cw - sq)]
    a = [(a_lin + 1) + (a_lin - 1) * cw + sq,
         -2 * ((a_lin - 1) + (a_lin + 1) * cw),
         (a_lin + 1) + (a_lin - 1) * cw - sq]
    return _sos_from_ba(np.array(b), np.array(a))


def high_shelf(fc: float, gain_db: float, sr: int, slope: float = 0.7) -> np.ndarray:
    a_lin = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * min(fc, 0.49 * sr) / sr
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / 2 * math.sqrt((a_lin + 1 / a_lin) * (1 / slope - 1) + 2)
    sq = 2 * math.sqrt(a_lin) * alpha
    b = [a_lin * ((a_lin + 1) + (a_lin - 1) * cw + sq),
         -2 * a_lin * ((a_lin - 1) + (a_lin + 1) * cw),
         a_lin * ((a_lin + 1) + (a_lin - 1) * cw - sq)]
    a = [(a_lin + 1) - (a_lin - 1) * cw + sq,
         2 * ((a_lin - 1) - (a_lin + 1) * cw),
         (a_lin + 1) - (a_lin - 1) * cw - sq]
    return _sos_from_ba(np.array(b), np.array(a))


def bandpass(fc: float, q: float, sr: int) -> np.ndarray:
    """RBJ band-pass with 0 dB peak gain. ``x + k*bp(x)`` is a peaking filter."""
    w0 = 2 * math.pi * min(fc, 0.49 * sr) / sr
    alpha = math.sin(w0) / (2 * q)
    cw = math.cos(w0)
    b = [alpha, 0.0, -alpha]
    a = [1 + alpha, -2 * cw, 1 - alpha]
    return _sos_from_ba(np.array(b), np.array(a))


def butter_highpass(fc: float, sr: int, order: int = 2) -> np.ndarray:
    return signal.butter(order, fc, btype="highpass", fs=sr, output="sos")


def butter_lowpass(fc: float, sr: int, order: int = 2) -> np.ndarray:
    return signal.butter(order, min(fc, 0.45 * sr), btype="lowpass", fs=sr, output="sos")


def butter_band(lo: float, hi: float, sr: int, order: int = 2) -> np.ndarray:
    hi = min(hi, 0.45 * sr)
    return signal.butter(order, [lo, hi], btype="bandpass", fs=sr, output="sos")


def apply_sos(sos: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Causal filtering along time (axis 0)."""
    return signal.sosfilt(sos, x, axis=0)


def apply_sos_zero_phase(sos: np.ndarray, x: np.ndarray) -> np.ndarray:
    return signal.sosfiltfilt(sos, x, axis=0)


def sos_response_db(sos: np.ndarray, freqs: np.ndarray, sr: int) -> np.ndarray:
    _, h = signal.sosfreqz(sos, worN=np.asarray(freqs, dtype=float), fs=sr)
    return 20 * np.log10(np.maximum(np.abs(h), 1e-12))


# --------------------------------------------------------------------------- K-weighting


@lru_cache(maxsize=16)
def k_weighting_sos(sr: int) -> np.ndarray:
    """ITU-R BS.1770-4 K-weighting filter for an arbitrary sample rate."""
    # Stage 1: high shelf (head acoustics)
    g, q, fc = 3.99984385397, 0.7071752369554193, 1681.9744509555319
    k = math.tan(math.pi * fc / sr)
    vh = 10 ** (g / 20.0)
    vb = vh ** 0.499666774155
    a0 = 1 + k / q + k * k
    b = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]
    a = [1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    # Stage 2: RLB high-pass
    q2, fc2 = 0.5003270373253953, 38.13547087613982
    k2 = math.tan(math.pi * fc2 / sr)
    a02 = 1 + k2 / q2 + k2 * k2
    b2 = [1.0, -2.0, 1.0]
    a2 = [1.0, 2 * (k2 * k2 - 1) / a02, (1 - k2 / q2 + k2 * k2) / a02]
    return np.vstack([np.concatenate([b, a]), np.concatenate([b2, a2])])


def k_weight(x: np.ndarray, sr: int) -> np.ndarray:
    return signal.sosfilt(k_weighting_sos(sr), np.asarray(x, dtype=np.float64), axis=0)


# --------------------------------------------------------------------------- crossovers


def split_bands(x: np.ndarray, crossovers: list[float], sr: int, order: int = 4) -> list[np.ndarray]:
    """Split into bands that sum back to ``x`` exactly (zero-phase complementary)."""
    bands = []
    rest = np.asarray(x, dtype=np.float64)
    for fc in crossovers:
        low = signal.sosfiltfilt(butter_lowpass(fc, sr, order // 2), rest, axis=0)
        bands.append(low)
        rest = rest - low
    bands.append(rest)
    return bands


# --------------------------------------------------------------------------- FIR curve EQ


def design_minimum_phase_fir(freqs_hz, gains_db, sr: int, ntaps: int = 4096) -> np.ndarray:
    """Minimum-phase FIR whose magnitude follows a smooth gain curve.

    ``freqs_hz``/``gains_db`` define control points; the curve is interpolated
    on a logarithmic frequency axis and held flat outside the given range.
    """
    nfft = max(4 * ntaps, 16384)
    grid = np.fft.rfftfreq(nfft, 1.0 / sr)
    logf = np.log10(np.maximum(grid, 1.0))
    curve = np.interp(logf, np.log10(np.asarray(freqs_hz, dtype=float)), np.asarray(gains_db, dtype=float))
    mag = 10 ** (curve / 20.0)
    # Real cepstrum method for a minimum-phase reconstruction.
    full = np.concatenate([mag, mag[-2:0:-1]])
    cep = np.fft.ifft(np.log(np.maximum(full, 1e-9))).real
    fold = np.zeros_like(cep)
    fold[0] = cep[0]
    fold[1:nfft // 2] = 2 * cep[1:nfft // 2]
    fold[nfft // 2] = cep[nfft // 2]
    h = np.fft.ifft(np.exp(np.fft.fft(fold))).real[:ntaps]
    window = np.ones(ntaps)
    fade = ntaps // 4
    window[-fade:] = 0.5 * (1 + np.cos(np.linspace(0, math.pi, fade)))
    return h * window


def apply_fir(h: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Apply a causal FIR, keeping the output aligned and the same length."""
    y = signal.oaconvolve(np.asarray(x, dtype=np.float64), h[:, None], mode="full", axes=0)
    return y[: x.shape[0]]


def fir_response_db(h: np.ndarray, freqs: np.ndarray, sr: int) -> np.ndarray:
    _, resp = signal.freqz(h, worN=np.asarray(freqs, dtype=float), fs=sr)
    return 20 * np.log10(np.maximum(np.abs(resp), 1e-12))


# --------------------------------------------------------------------------- oversampling


@lru_cache(maxsize=4)
def _true_peak_phases(oversample: int = 4, taps_per_phase: int = 12) -> tuple[np.ndarray, int]:
    """Polyphase interpolation filter in the style of ITU-R BS.1770-4 Annex 2 (48 taps, 4 phases)."""
    n = oversample * taps_per_phase
    h = signal.firwin(n, 1.0 / oversample, window=("kaiser", 6.0)) * oversample
    phases = np.stack([h[k::oversample] for k in range(oversample)])
    # Filter delay is (n-1)/2 upsampled samples; shifting by this many input samples places
    # all phases inside [t, t+1).
    shift = int(math.ceil((n - 1) / 2 / oversample))
    return phases, shift


def true_peak_envelope(x: np.ndarray, oversample: int = 4, chunk: int = 1 << 20) -> np.ndarray:
    """Per-sample maximum absolute inter-sample value across channels.

    Element ``t`` is the largest magnitude of the 4x interpolated signal within
    [t, t+1) sample periods (and of the sample itself), stereo-linked. Uses a
    48-tap polyphase interpolator applied chunk-wise so memory stays bounded.
    """
    x = np.asarray(x)
    if x.ndim == 1:
        x = x[:, None]
    n = x.shape[0]
    phases, shift = _true_peak_phases(oversample)
    taps = phases.shape[1]
    out = np.abs(x).max(axis=1).astype(np.float32)
    phases32 = phases.astype(np.float32)
    for start in range(0, n, chunk):
        stop = min(n, start + chunk)
        a = max(0, start + shift - taps + 1)
        b = min(n, stop + shift)
        lo = start + shift - a
        view = out[start:stop]
        for ch in range(x.shape[1]):
            seg = np.asarray(x[a:b, ch], dtype=np.float32)
            for k in range(oversample):
                y = np.convolve(seg, phases32[k], mode="full")[lo:lo + (stop - start)]
                np.abs(y, out=y)
                np.maximum(view[: len(y)], y, out=view[: len(y)])
    return out


def db(x, floor: float = -200.0):
    x = np.asarray(x, dtype=np.float64)
    with np.errstate(divide="ignore"):
        out = 20 * np.log10(np.abs(x))
    return np.maximum(out, floor)


def power_db(x, floor: float = -200.0):
    x = np.asarray(x, dtype=np.float64)
    with np.errstate(divide="ignore"):
        out = 10 * np.log10(np.abs(x))
    return np.maximum(out, floor)


def from_db(value):
    return 10 ** (np.asarray(value, dtype=np.float64) / 20.0)


def frame_reduce(x: np.ndarray, hop: int, func=np.max) -> np.ndarray:
    """Reduce a 1-D array into non-overlapping frames of ``hop`` samples."""
    n = (len(x) // hop) * hop
    if n == 0:
        return np.array([func(x)]) if len(x) else np.zeros(0)
    core = func(x[:n].reshape(-1, hop), axis=1)
    if n < len(x):
        core = np.append(core, func(x[n:]))
    return core
