"""Deterministic synthetic programme material for tests, examples and regression.

The generated recording contains clearly differentiated passages:

1. quiet sustained pad (verse-like, low level)
2. loud dense section (sustained chords, bass and noise)
3. transient-heavy drum section
4. dynamic section alternating between loud hits and quiet gaps
"""

from __future__ import annotations

import numpy as np

SECTION_NAMES = ("quiet", "loud", "dense", "transient")


def _adsr(n: int, sr: int, attack=0.005, decay=0.1, sustain=0.6, release=0.2) -> np.ndarray:
    env = np.full(n, sustain)
    a = min(n, int(attack * sr))
    d = min(n - a, int(decay * sr))
    r = min(n, int(release * sr))
    env[:a] = np.linspace(0, 1, a, endpoint=False)
    env[a:a + d] = np.linspace(1, sustain, d, endpoint=False)
    if r:
        env[-r:] *= np.linspace(1, 0, r)
    return env


def _kick(sr: int, rng) -> np.ndarray:
    n = int(0.35 * sr)
    t = np.arange(n) / sr
    freq = 45 + 90 * np.exp(-t * 25)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    return np.sin(phase) * np.exp(-t * 9)


def _snare(sr: int, rng) -> np.ndarray:
    n = int(0.25 * sr)
    t = np.arange(n) / sr
    noise = rng.standard_normal(n) * np.exp(-t * 22)
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30)
    return 0.6 * noise + 0.5 * tone


def _hat(sr: int, rng) -> np.ndarray:
    n = int(0.06 * sr)
    t = np.arange(n) / sr
    noise = rng.standard_normal(n)
    noise = np.diff(np.concatenate([[0], noise]))  # crude high-pass
    return 0.3 * noise * np.exp(-t * 80)


def _place(buf: np.ndarray, sound: np.ndarray, start: int, gain: float, pan: float = 0.0) -> None:
    end = min(len(buf), start + len(sound))
    if end <= start:
        return
    s = sound[: end - start] * gain
    buf[start:end, 0] += s * np.sqrt(0.5 * (1 - pan))
    buf[start:end, 1] += s * np.sqrt(0.5 * (1 + pan))


def _chord(n: int, sr: int, root: float, rng, detune: float = 0.003) -> np.ndarray:
    t = np.arange(n) / sr
    out = np.zeros((n, 2))
    for ratio, amp in ((1.0, 0.5), (1.25, 0.35), (1.5, 0.35), (2.0, 0.2)):
        for ch, d in ((0, -detune), (1, detune)):
            f = root * ratio * (1 + d)
            wave = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t) + 0.12 * np.sin(6 * np.pi * f * t)
            out[:, ch] += amp * wave
    return out


def generate_programme(sr: int = 44100, section_seconds: float = 6.0, seed: int = 1234) -> np.ndarray:
    """Return a float32 stereo test recording (about 4 x ``section_seconds``)."""
    rng = np.random.default_rng(seed)
    sec = int(section_seconds * sr)
    total = sec * 4
    out = np.zeros((total, 2))
    beat = int(0.5 * sr)  # 120 BPM

    # 1. Quiet sustained pad
    pad = _chord(sec, sr, 220.0, rng) * _adsr(sec, sr, 0.8, 0.5, 0.8, 0.8)[:, None]
    out[:sec] += 0.05 * pad

    # 2. Loud section: chords, bass, moderate drums
    s2 = slice(sec, 2 * sec)
    chords = _chord(sec, sr, 196.0, rng) * _adsr(sec, sr, 0.05, 0.3, 0.9, 0.3)[:, None]
    t = np.arange(sec) / sr
    bass = (np.sin(2 * np.pi * 49 * t) + 0.3 * np.sin(2 * np.pi * 98 * t))[:, None] * 0.5
    out[s2] += 0.18 * chords + 0.22 * bass
    for b in range(0, sec, beat):
        _place(out, _kick(sr, rng), sec + b, 0.55)
        if (b // beat) % 2 == 1:
            _place(out, _snare(sr, rng), sec + b, 0.35, 0.1)

    # 3. Dense section: sustained wall of sound with noise and harsh upper mids
    s3 = slice(2 * sec, 3 * sec)
    dense = _chord(sec, sr, 261.6, rng) + _chord(sec, sr, 329.6, rng)
    noise = rng.standard_normal((sec, 2))
    from scipy import signal

    sos = signal.butter(2, [2500, 4500], btype="bandpass", fs=sr, output="sos")
    harsh = signal.sosfilt(sos, noise, axis=0)
    swell = 0.5 + 0.5 * np.sin(2 * np.pi * 0.25 * t)[:, None]
    out[s3] += 0.16 * dense + 0.3 * harsh * (swell > 0.9) + 0.25 * bass
    for b in range(0, sec, beat // 2):
        _place(out, _kick(sr, rng), 2 * sec + b, 0.15)
        _place(out, _hat(sr, rng), 2 * sec + b + beat // 4, 0.25, 0.4)

    # 4. Transient-heavy, dynamic drum section
    for i, b in enumerate(range(0, sec, beat // 2)):
        start = 3 * sec + b
        _place(out, _kick(sr, rng), start, 0.8 if i % 4 == 0 else 0.45)
        if i % 4 == 2:
            _place(out, _snare(sr, rng), start, 0.7, -0.1)
        _place(out, _hat(sr, rng), start + beat // 4, 0.35, 0.5)
    sparse = _chord(sec, sr, 174.6, rng) * _adsr(sec, sr, 0.01, 0.4, 0.15, 0.4)[:, None]
    out[3 * sec:] += 0.06 * sparse

    # Gentle fade in/out so the boundaries are natural
    fade = int(0.05 * sr)
    out[:fade] *= np.linspace(0, 1, fade)[:, None]
    out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    peak = np.max(np.abs(out))
    out *= 10 ** (-3.0 / 20) / peak  # peak at -3 dBFS, unmastered
    return out.astype(np.float32)


def section_bounds(sr: int = 44100, section_seconds: float = 6.0) -> dict[str, tuple[float, float]]:
    return {name: (i * section_seconds, (i + 1) * section_seconds) for i, name in enumerate(SECTION_NAMES)}


def sine(freq: float, seconds: float, sr: int = 48000, amplitude: float = 0.5, stereo: bool = True) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    x = amplitude * np.sin(2 * np.pi * freq * t)
    if stereo:
        x = np.stack([x, x], axis=1)
    return x.astype(np.float64)


def pink_noise(seconds: float, sr: int = 48000, seed: int = 7, level_dbfs: float = -20.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    white = rng.standard_normal((n, 2))
    spec = np.fft.rfft(white, axis=0)
    f = np.fft.rfftfreq(n, 1 / sr)
    f[0] = f[1]
    spec /= np.sqrt(f)[:, None]
    spec[0] = 0.0  # no DC component
    x = np.fft.irfft(spec, n=n, axis=0)
    x /= np.sqrt(np.mean(x ** 2))
    return x * 10 ** (level_dbfs / 20)
