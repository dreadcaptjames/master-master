"""Verification of exported files by re-opening and measuring them.

Measurements are made on the actual file written to disk (decoded with
FFmpeg for MP3/M4A), not on the internal floating-point buffer.
"""

from __future__ import annotations

import math
import os
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

from . import loudness
from .analysis import spectral_profile
from .audio_io import _subprocess_flags
from .filters import db, true_peak_envelope


@dataclass
class Check:
    name: str
    status: str  # pass | warn | fail
    message: str
    value: Optional[float] = None


@dataclass
class FileReport:
    path: str
    format_key: str
    checks: list[Check] = field(default_factory=list)
    measurements: dict = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(c.status != "fail" for c in self.checks)

    @property
    def warnings(self) -> list[str]:
        return [c.message for c in self.checks if c.status == "warn"]

    @property
    def status(self) -> str:
        if not self.passed:
            return "fail"
        return "warn" if self.warnings else "pass"

    def to_dict(self) -> dict:
        return {"path": self.path, "format": self.format_key, "status": self.status,
                "checks": [asdict(c) for c in self.checks],
                "measurements": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.measurements.items()}}


def decode_file(path: Path, ffmpeg: Optional[str], workdir: Path) -> tuple[np.ndarray, int]:
    """Decode a file to float32 (frames, channels). Lossless files use libsndfile."""
    if path.suffix.lower() in (".wav", ".flac", ".aiff", ".aif"):
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return data, int(sr)
    if not ffmpeg:
        raise RuntimeError("FFmpeg is required to decode this file for verification.")
    fd, tmp = tempfile.mkstemp(suffix=".wav", dir=workdir)
    os.close(fd)
    try:
        proc = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                               "-c:a", "pcm_f32le", tmp], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", **_subprocess_flags())
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[-400:] or "decode failed")
        data, sr = sf.read(tmp, dtype="float32", always_2d=True)
        return data, int(sr)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def aligned_snr(reference: np.ndarray, test: np.ndarray, max_lag: int = 8192, seconds: int = 30, sr: int = 44100) -> tuple[float, int]:
    """Signal-to-difference ratio after aligning ``test`` to ``reference`` (dB)."""
    n = min(len(reference), len(test), seconds * sr)
    if n < 1024:
        return 0.0, 0
    start = min(len(reference), len(test)) // 4
    n = min(n, len(reference) - start, len(test) - start - max_lag)
    if n < 1024:
        start = 0
        n = min(len(reference), len(test)) - max_lag
        if n < 1024:
            return 0.0, 0
    ref = reference[start:start + n, 0].astype(np.float64)
    seg = test[start:start + n + max_lag, 0].astype(np.float64)
    size = 1 << int(math.ceil(math.log2(len(seg) + len(ref))))
    corr = np.fft.irfft(np.fft.rfft(seg, size) * np.conj(np.fft.rfft(ref, size)), size)
    lag = int(np.argmax(corr[: max_lag + 1]))
    aligned = test[start + lag:start + lag + n, :].astype(np.float64)
    refc = reference[start:start + n, :].astype(np.float64)
    m = min(len(aligned), len(refc))
    noise = np.mean((aligned[:m] - refc[:m]) ** 2)
    power = np.mean(refc[:m] ** 2)
    if noise <= 1e-20:
        return 120.0, lag
    return float(10 * math.log10(power / noise)), lag


def verify_file(path: Path, format_key: str, master: np.ndarray, sr_expected: int, ceiling_dbtp: float,
                ffmpeg: Optional[str], workdir: Path, lossy: bool) -> FileReport:
    """Re-open an exported file and compare it against the approved master."""
    report = FileReport(str(path), format_key)
    add = report.checks.append
    if not path.is_file() or path.stat().st_size == 0:
        add(Check("exists", "fail", "File was not written or is empty."))
        return report
    try:
        data, sr = decode_file(path, ffmpeg, workdir)
    except Exception as exc:  # decode failure
        add(Check("decode", "fail", f"Could not decode the exported file: {exc}"))
        return report
    add(Check("decode", "pass", "File decodes successfully."))
    report.measurements["sample_rate"] = sr
    report.measurements["channels"] = int(data.shape[1])
    report.measurements["file_size_bytes"] = path.stat().st_size
    add(Check("channels", "pass" if data.shape[1] == 2 else "fail", f"{data.shape[1]} channel(s).", data.shape[1]))
    add(Check("sample_rate", "pass" if sr == sr_expected else "fail", f"Sample rate {sr} Hz (expected {sr_expected} Hz).", sr))
    expected_s = master.shape[0] / float(sr_expected)
    actual_s = data.shape[0] / float(sr)
    diff_ms = (actual_s - expected_s) * 1000.0
    report.measurements["duration_seconds"] = actual_s
    report.measurements["duration_difference_ms"] = diff_ms
    if abs(diff_ms) <= (60.0 if lossy else 0.5):
        add(Check("duration", "pass", f"Duration {actual_s:.3f} s ({diff_ms:+.1f} ms).", diff_ms))
    elif abs(diff_ms) <= 250.0 and lossy:
        add(Check("duration", "warn", f"Duration differs by {diff_ms:+.1f} ms (encoder padding).", diff_ms))
    else:
        add(Check("duration", "fail", f"Unexpected duration change of {diff_ms:+.1f} ms.", diff_ms))
    finite = bool(np.all(np.isfinite(data)))
    add(Check("finite", "pass" if finite else "fail", "All samples finite." if finite else "Invalid sample values."))
    data = np.nan_to_num(data)
    lufs = loudness.integrated_loudness(data, sr)
    master_lufs = loudness.integrated_loudness(master, sr_expected)
    report.measurements["integrated_lufs"] = lufs
    report.measurements["master_lufs"] = master_lufs
    if lufs < -70:
        add(Check("silence", "fail", "Exported audio is silent."))
    else:
        add(Check("silence", "pass", f"Integrated loudness {lufs:.2f} LUFS."))
    ldiff = lufs - master_lufs
    tol = 0.5 if lossy else 0.1
    add(Check("loudness", "pass" if abs(ldiff) <= tol else "warn",
              f"Loudness differs from the approved master by {ldiff:+.2f} LU.", ldiff))
    tp = float(db(true_peak_envelope(data).max()))
    sp = float(db(np.abs(data).max()))
    report.measurements["true_peak_dbtp"] = tp
    report.measurements["sample_peak_dbfs"] = sp
    if sp >= 0.0 and not lossy:
        add(Check("clipping", "fail", f"Sample peak {sp:.2f} dBFS reaches full scale."))
    if tp <= ceiling_dbtp + 0.05:
        add(Check("true_peak", "pass", f"True peak {tp:.2f} dBTP (ceiling {ceiling_dbtp:.2f}).", tp))
    elif lossy:
        add(Check("true_peak", "warn", f"Encoded true peak {tp:.2f} dBTP exceeds the {ceiling_dbtp:.2f} dBTP ceiling by "
                                       f"{tp - ceiling_dbtp:.2f} dB (lossy encoding overshoot).", tp))
    else:
        add(Check("true_peak", "fail", f"True peak {tp:.2f} dBTP exceeds the ceiling {ceiling_dbtp:.2f} dBTP.", tp))
    if sr == sr_expected:
        snr, lag = aligned_snr(master, data, sr=sr)
        report.measurements["aligned_snr_db"] = snr
        report.measurements["alignment_lag_samples"] = lag
        threshold = 12.0 if lossy else 60.0
        add(Check("waveform", "pass" if snr >= threshold else ("warn" if lossy else "fail"),
                  f"Signal-to-difference ratio vs master {snr:.1f} dB (lag {lag} samples).", snr))
        try:
            pa, pb = spectral_profile(master, sr), spectral_profile(data, sr)
            worst = max(abs(pa["regions"][k] - pb["regions"][k]) for k in pa["regions"] if k not in ("Brilliance", "Sub"))
            report.measurements["max_region_difference_db"] = worst
            add(Check("spectrum", "pass" if worst <= 1.5 else "warn",
                      f"Largest broad spectral difference {worst:.2f} dB (below 6 kHz).", worst))
        except Exception:
            pass
    return report
