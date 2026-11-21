"""Whole-recording technical analysis.

Every measurement here is computed over the complete recording. Results are
used by the decision engine, displayed in the GUI and written to reports.
Thresholds used for flags are defined in :data:`THRESHOLDS` and documented in
``docs/MEASUREMENTS.md``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Optional

import numpy as np
from scipy import signal

from . import loudness
from .filters import (apply_sos_zero_phase, butter_highpass, butter_lowpass, db, frame_reduce,
                      power_db, true_peak_envelope)
from .jobs import Progress, null_progress

# Broad spectral regions used for tonal decisions and display.
REGIONS: list[tuple[str, float, float]] = [
    ("Sub", 20.0, 60.0),
    ("Bass", 60.0, 250.0),
    ("Low-mid", 250.0, 500.0),
    ("Mid", 500.0, 2000.0),
    ("Upper-mid", 2000.0, 4000.0),
    ("Presence", 4000.0, 6000.0),
    ("Brilliance", 6000.0, 20000.0),
]

# Standard 1/3-octave centres from 25 Hz to 16 kHz.
THIRD_OCTAVE_CENTRES = np.array([1000.0 * 2 ** (n / 3.0) for n in range(-16, 13)])

THRESHOLDS = {
    "dc_offset_dbfs": -50.0,            # |DC| above this is corrected
    "subsonic_ratio_db": -24.0,         # energy below 25 Hz relative to total
    "clip_level": 0.9995,               # fraction of the maximum sample treated as flat-topped
    "clip_min_run": 3,                  # consecutive samples at clip level
    "silence_dbfs": -60.0,
    "abrupt_boundary_dbfs": -30.0,      # level of the first/last 10 ms
    "lf_correlation_warn": 0.5,         # below 120 Hz
    "lf_side_ratio_warn_db": -9.0,      # side/mid energy below 120 Hz
    "correlation_warn": 0.0,
    "tonal_tolerance_db": 2.5,          # region deviation before tonal EQ engages
    "intermittent_excess_db": 6.0,      # band rise above its median relative level
    "intermittent_protrusion_db": 4.0,  # ... and above neighbouring bands
    "highly_compressed_crest_db": 8.0,
    "transient_threshold_db": 6.0,
}


def target_third_octave_curve(freqs: np.ndarray) -> np.ndarray:
    """Smooth reference tonal-balance model (relative dB per 1/3-octave band).

    A broad, genre-neutral description of commercially released stereo
    material: flat 40-160 Hz, falling about 3.2 dB/octave above, with a
    natural roll-off at both extremes. Used only as a tolerance corridor
    centre, never as a target to copy exactly.
    """
    f = np.asarray(freqs, dtype=float)
    curve = np.where(f > 160.0, -3.2 * np.log2(f / 160.0), 0.0)
    curve = curve - np.where(f < 40.0, 6.0 * np.log2(40.0 / f), 0.0)
    curve = curve - np.where(f > 12000.0, 6.0 * np.log2(f / 12000.0), 0.0)
    return curve


@dataclass
class TimeSeries:
    """Display/decision time series sampled every ``hop`` seconds."""

    hop: float
    momentary_lufs: np.ndarray
    short_term_lufs: np.ndarray
    rms_db: np.ndarray
    peak_db: np.ndarray
    crest_db: np.ndarray
    correlation: np.ndarray
    centroid_hz: np.ndarray
    transient_db: np.ndarray

    def to_dict(self, max_points: int = 600) -> dict:
        out = {"hop_seconds": self.hop}
        for name in ("momentary_lufs", "short_term_lufs", "rms_db", "peak_db", "crest_db",
                     "correlation", "centroid_hz", "transient_db"):
            arr = np.asarray(getattr(self, name), dtype=float)
            step = max(1, int(math.ceil(len(arr) / max_points)))
            out[name] = [round(float(v), 2) for v in arr[::step]]
            out[name + "_hop_seconds"] = self.hop * step
        return out


@dataclass
class AnalysisResult:
    sample_rate: int
    duration: float
    integrated_lufs: float
    loudness_range_lu: float
    max_momentary_lufs: float
    max_short_term_lufs: float
    sample_peak_dbfs: float
    true_peak_dbtp: float
    true_peak_per_channel: list[float]
    rms_dbfs: float
    crest_factor_db: float
    peak_to_loudness_ratio: float
    dynamic_range_db: float
    short_term_spread_lu: float
    correlation: float
    side_to_mid_db: float
    lf_correlation: float
    lf_side_to_mid_db: float
    mono_fold_change_db: float
    dc_offset: list[float]
    dc_offset_dbfs: float
    subsonic_ratio_db: float
    region_levels_db: dict[str, float]
    region_deviation_db: dict[str, float]
    third_octave_db: list[float]
    third_octave_deviation_db: list[float]
    spectral_centroid_hz: float
    low_frequency_buildup: bool
    high_frequency_excess: bool
    intermittent_excess: list[dict]
    transient_count: int
    transient_density_per_s: float
    transient_intensity_db: float
    transient_times: np.ndarray
    clipped_runs: int
    clipping_suspected: bool
    leading_silence_s: float
    trailing_silence_s: float
    internal_silences: list[tuple[float, float]]
    abrupt_start: bool
    abrupt_end: bool
    series: TimeSeries
    flags: list[dict] = field(default_factory=list)

    def summary(self) -> dict:
        """Scalar values suitable for tables and reports."""
        data = asdict(self)
        data.pop("series")
        data["transient_times"] = [round(float(t), 3) for t in self.transient_times[:2000]]
        return _jsonable(data)

    def to_dict(self) -> dict:
        data = self.summary()
        data["series"] = self.series.to_dict()
        return data


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_jsonable(v) for v in value.tolist()]
    if isinstance(value, (np.floating, float)):
        v = float(value)
        return round(v, 4) if math.isfinite(v) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


# --------------------------------------------------------------------------- helpers


def _correlation(a: np.ndarray, b: np.ndarray) -> float:
    den = math.sqrt(float(np.dot(a, a)) * float(np.dot(b, b)))
    if den <= 1e-20:
        return 1.0
    return float(np.dot(a, b) / den)


def _welch_psd(mono_power_source: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    nper = int(2 ** round(math.log2(sr * 0.17)))  # ~8192 at 48 kHz
    left = mono_power_source[:, 0].astype(np.float64)
    right = mono_power_source[:, 1].astype(np.float64)
    f, pl = signal.welch(left, fs=sr, nperseg=nper, noverlap=nper // 2, window="hann")
    _, pr = signal.welch(right, fs=sr, nperseg=nper, noverlap=nper // 2, window="hann")
    return f, 0.5 * (pl + pr)


def band_energy_db(freqs: np.ndarray, psd: np.ndarray, lo: float, hi: float, total: float) -> float:
    mask = (freqs >= lo) & (freqs < hi)
    energy = float(psd[mask].sum()) if mask.any() else 0.0
    return float(power_db(max(energy, 1e-30) / max(total, 1e-30)))


def third_octave_levels(freqs: np.ndarray, psd: np.ndarray, centres=THIRD_OCTAVE_CENTRES) -> np.ndarray:
    total = float(psd.sum()) + 1e-30
    edges_lo = centres / 2 ** (1 / 6)
    edges_hi = centres * 2 ** (1 / 6)
    levels = []
    for lo, hi in zip(edges_lo, edges_hi):
        levels.append(band_energy_db(freqs, psd, lo, hi, total))
    return np.array(levels)


def spectral_profile(x: np.ndarray, sr: int) -> dict:
    """Loudness-independent broad spectral description (used for references too)."""
    f, psd = _welch_psd(x, sr)
    total = float(psd[(f >= 20)].sum()) + 1e-30
    regions = {name: band_energy_db(f, psd, lo, min(hi, sr / 2), total) for name, lo, hi in REGIONS}
    centres = THIRD_OCTAVE_CENTRES[THIRD_OCTAVE_CENTRES < 0.45 * sr]
    thirds = third_octave_levels(f, psd, centres)
    centroid = float((f * psd).sum() / (psd.sum() + 1e-30))
    return {"freqs": f, "psd": psd, "regions": regions, "third_centres": centres,
            "third_db": thirds, "centroid": centroid, "total": total}


def region_deviation(third_centres: np.ndarray, third_db: np.ndarray) -> tuple[dict, np.ndarray]:
    """Deviation of each region from the tonal model after a best-fit offset."""
    model = target_third_octave_curve(third_centres)
    fit_mask = (third_centres >= 200) & (third_centres <= 5000)
    offset = float(np.mean(third_db[fit_mask] - model[fit_mask])) if fit_mask.any() else 0.0
    dev = third_db - (model + offset)
    regions = {}
    for name, lo, hi in REGIONS:
        mask = (third_centres >= lo) & (third_centres < hi)
        regions[name] = float(dev[mask].mean()) if mask.any() else 0.0
    return regions, dev


def transient_envelope(x: np.ndarray, sr: int, hop_ms: float = 1.0) -> tuple[np.ndarray, float]:
    """Onset strength (fast peak level minus slow average level, dB) at ~1 ms hop."""
    mono = 0.5 * (x[:, 0].astype(np.float64) + x[:, 1].astype(np.float64))
    hop = max(1, int(sr * hop_ms / 1000.0))
    fast = frame_reduce(np.abs(mono), hop, np.max)
    # 5 ms running maximum removes waveform ripple of low-frequency content
    fast = _running_max(fast, max(1, int(round(5.0 / hop_ms))))
    fast_db = db(fast, -120.0)
    alpha = math.exp(-1.0 / (0.05 * 1000.0 / hop_ms))
    slow = signal.lfilter([1 - alpha], [1, -alpha], fast)
    slow_db = db(slow, -120.0)
    strength = fast_db - slow_db
    strength[fast_db < -50] = 0.0
    return strength, hop / float(sr)


def detect_transients(strength: np.ndarray, frame_s: float, threshold_db: float) -> np.ndarray:
    distance = max(1, int(0.05 / frame_s))
    peaks, props = signal.find_peaks(strength, height=threshold_db, distance=distance)
    return peaks


def _silence_regions(x: np.ndarray, sr: int, threshold_db: float):
    hop = max(1, int(0.05 * sr))
    mono_sq = np.mean(np.asarray(x, dtype=np.float64) ** 2, axis=1)
    rms = np.sqrt(frame_reduce(mono_sq, hop, np.mean))
    silent = db(rms) < threshold_db
    frame_s = hop / sr
    n = len(silent)
    lead = 0
    while lead < n and silent[lead]:
        lead += 1
    trail = 0
    while trail < n - lead and silent[n - 1 - trail]:
        trail += 1
    internal = []
    i = lead
    while i < n - trail:
        if silent[i]:
            j = i
            while j < n - trail and silent[j]:
                j += 1
            if (j - i) * frame_s >= 1.0:
                internal.append((round(i * frame_s, 2), round(j * frame_s, 2)))
            i = j
        else:
            i += 1
    return lead * frame_s, trail * frame_s, internal


def count_clipped_runs(x: np.ndarray, level_fraction: float, min_run: int) -> int:
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak < 0.98:
        return 0
    runs = 0
    for ch in range(x.shape[1]):
        hot = np.abs(x[:, ch]) >= peak * level_fraction
        if not hot.any():
            continue
        d = np.diff(np.concatenate([[0], hot.astype(np.int8), [0]]))
        starts = np.flatnonzero(d == 1)
        stops = np.flatnonzero(d == -1)
        runs += int(np.sum((stops - starts) >= min_run))
    return runs


def stft_band_matrix(x: np.ndarray, sr: int, centres: np.ndarray, frame_s: float = 0.046):
    """Per-frame 1/3-octave band energies (dB) computed chunk-wise."""
    mono = 0.5 * (x[:, 0].astype(np.float64) + x[:, 1].astype(np.float64))
    nfft = int(2 ** round(math.log2(frame_s * sr * 2)))
    hop = nfft // 2
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    lo = centres / 2 ** (1 / 6)
    hi = centres * 2 ** (1 / 6)
    mapping = np.zeros((len(freqs), len(centres)))
    for k, (a, b) in enumerate(zip(lo, hi)):
        mapping[(freqs >= a) & (freqs < b), k] = 1.0
    window = np.hanning(nfft)
    nframes = max(0, (len(mono) - nfft) // hop + 1)
    out = np.empty((nframes, len(centres)), dtype=np.float32)
    totals = np.empty(nframes, dtype=np.float32)
    chunk = 512
    for start in range(0, nframes, chunk):
        stop = min(nframes, start + chunk)
        idx = (np.arange(start, stop) * hop)[:, None] + np.arange(nfft)[None, :]
        frames = mono[idx] * window
        spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        out[start:stop] = power_db(spec @ mapping + 1e-20)
        totals[start:stop] = power_db(spec.sum(axis=1) + 1e-20)
    return out, totals, hop / float(sr)


def intermittent_excess(x: np.ndarray, sr: int) -> list[dict]:
    """Find bands that become prominent only at particular moments."""
    centres = THIRD_OCTAVE_CENTRES[(THIRD_OCTAVE_CENTRES >= 200) & (THIRD_OCTAVE_CENTRES <= min(10000, 0.4 * sr))]
    bands, totals, frame_s = stft_band_matrix(x, sr, centres)
    if bands.shape[0] < 20:
        return []
    # Average three frames (~70-140 ms): genuine problems persist, random spectral
    # fluctuation of narrow bands does not.
    kernel = np.ones(3) / 3.0
    lin = 10 ** (bands.astype(np.float64) / 10.0)
    lin = np.apply_along_axis(lambda c: np.convolve(c, kernel, mode="same"), 0, lin)
    bands = power_db(lin + 1e-20).astype(np.float32)
    tot = np.convolve(10 ** (totals.astype(np.float64) / 10.0), kernel, mode="same")
    totals = power_db(tot + 1e-20).astype(np.float32)
    active = totals > (np.percentile(totals, 90) - 30)
    if active.sum() < 20:
        return []
    rel = bands[active] - totals[active, None]
    median = np.median(rel, axis=0)
    rise = rel - median
    neighbour = np.zeros_like(rise)
    neighbour[:, 1:-1] = 0.5 * (rise[:, :-2] + rise[:, 2:])
    neighbour[:, 0] = rise[:, 1]
    neighbour[:, -1] = rise[:, -2]
    flagged = (rise > THRESHOLDS["intermittent_excess_db"]) & (
        rise - neighbour > THRESHOLDS["intermittent_protrusion_db"])
    fraction = flagged.mean(axis=0)
    p98 = np.percentile(rise, 98, axis=0)
    results = []
    for k in np.argsort(-fraction):
        if fraction[k] < 0.005 or fraction[k] > 0.25:
            continue
        if any(abs(math.log2(centres[k] / r["frequency_hz"])) < 0.67 for r in results):
            continue
        results.append({
            "frequency_hz": float(centres[k]),
            "fraction_of_time": float(fraction[k]),
            "typical_rise_db": float(p98[k]),
            "median_relative_db": float(median[k]),
        })
        if len(results) >= 3:
            break
    return results


# --------------------------------------------------------------------------- main entry


def analyze(x: np.ndarray, sr: int, progress: Optional[Progress] = None, hop_s: float = 0.1,
            detect_intermittent: bool = True) -> AnalysisResult:
    """Analyse a complete stereo recording (frames, 2).

    ``detect_intermittent=False`` skips the intermittent-excess scan, which is
    only needed to plan dynamic EQ on the original mix.
    """
    progress = progress or null_progress()
    x = np.asarray(x)
    n = x.shape[0]
    duration = n / float(sr)
    xd = x.astype(np.float64)
    progress.update(0.02, "Measuring loudness")

    kw = loudness.kweighted_power(xd, sr)
    integrated = loudness.integrated_from_power(kw, sr)
    mom, _ = loudness.momentary_series(kw, sr, hop_s)
    st, _ = loudness.short_term_series(kw, sr, hop_s)
    lra = loudness.loudness_range(st)
    del kw
    progress.update(0.18, "Estimating true peak (4x oversampling)")

    tp_per_ch = [float(db(true_peak_envelope(xd[:, ch:ch + 1]).max())) for ch in range(2)]
    true_peak = max(tp_per_ch)
    sample_peak = float(db(np.abs(xd).max()))
    progress.update(0.38, "Measuring energy and stereo image")

    mean_sq = float(np.mean(xd ** 2))
    rms_dbfs = float(power_db(mean_sq))
    crest = sample_peak - rms_dbfs

    hop = max(1, int(round(hop_s * sr)))
    sq = np.mean(xd ** 2, axis=1)
    rms_series = power_db(frame_reduce(sq, hop, np.mean), -120)
    peak_series = db(frame_reduce(np.abs(xd).max(axis=1), hop, np.max), -120)
    # Crest per 1 s window (peak vs RMS), resampled to hop grid.
    win = max(1, int(1.0 / hop_s))
    kernel = np.ones(win) / win
    rms_1s = power_db(np.convolve(frame_reduce(sq, hop, np.mean), kernel, mode="same") + 1e-20, -120)
    peak_1s = db(_running_max(frame_reduce(np.abs(xd).max(axis=1), hop, np.max), win), -120)
    crest_series = np.where(rms_1s > -70, peak_1s - rms_1s, 0.0)

    left, right = xd[:, 0], xd[:, 1]
    correlation = _correlation(left, right)
    lr = frame_reduce(left * right, hop, np.sum)
    ll = frame_reduce(left * left, hop, np.sum)
    rr = frame_reduce(right * right, hop, np.sum)
    lr1 = np.convolve(lr, kernel, mode="same")
    den = np.sqrt(np.convolve(ll, kernel, mode="same") * np.convolve(rr, kernel, mode="same"))
    corr_series = np.where(den > 1e-12, lr1 / np.maximum(den, 1e-20), 1.0)

    mid = 0.5 * (left + right)
    side = 0.5 * (left - right)
    side_to_mid = float(power_db((np.mean(side ** 2) + 1e-20) / (np.mean(mid ** 2) + 1e-20)))
    lp = butter_lowpass(120.0, sr, 2)
    lf = apply_sos_zero_phase(lp, xd)
    lf_corr = _correlation(lf[:, 0], lf[:, 1])
    lf_mid = 0.5 * (lf[:, 0] + lf[:, 1])
    lf_side = 0.5 * (lf[:, 0] - lf[:, 1])
    lf_side_ratio = float(power_db((np.mean(lf_side ** 2) + 1e-20) / (np.mean(lf_mid ** 2) + 1e-20)))
    del lf, lf_mid, lf_side
    mono_change = float(power_db((np.mean(mid ** 2) + 1e-20) / (mean_sq + 1e-20)))
    del mid, side
    progress.update(0.5, "Analysing spectral balance")

    dc = [float(np.mean(xd[:, 0])), float(np.mean(xd[:, 1]))]
    dc_db = float(db(max(abs(dc[0]), abs(dc[1]), 1e-12)))

    prof = spectral_profile(xd, sr)
    f, psd = prof["freqs"], prof["psd"]
    subsonic = band_energy_db(f, psd, 0.5, 25.0, prof["total"])
    reg_dev, third_dev = region_deviation(prof["third_centres"], prof["third_db"])
    tol = THRESHOLDS["tonal_tolerance_db"]
    lf_buildup = reg_dev["Low-mid"] > tol or reg_dev["Bass"] > tol + 1.0
    hf_excess = reg_dev["Presence"] > tol or reg_dev["Brilliance"] > tol or reg_dev["Upper-mid"] > tol

    # Spectral centroid over time (1 s frames)
    centroid_series = _centroid_series(xd, sr, hop_s)
    progress.update(0.65, "Detecting intermittent spectral excess")
    inter = intermittent_excess(xd, sr) if detect_intermittent else []
    progress.update(0.78, "Detecting transients")

    strength, frame_s = transient_envelope(xd, sr)
    peaks = detect_transients(strength, frame_s, THRESHOLDS["transient_threshold_db"])
    t_times = peaks * frame_s
    t_intensity = float(np.mean(np.sort(strength[peaks])[-max(1, len(peaks) // 2):])) if len(peaks) else 0.0
    ratio = max(1, int(round(hop_s / frame_s)))
    trans_series = frame_reduce(strength, ratio, np.max)

    clipped = count_clipped_runs(xd, THRESHOLDS["clip_level"], THRESHOLDS["clip_min_run"])
    lead, trail, internal = _silence_regions(xd, sr, THRESHOLDS["silence_dbfs"])
    edge = max(1, int(0.01 * sr))
    start_db = float(db(np.abs(xd[:edge]).max()))
    end_db = float(db(np.abs(xd[-edge:]).max()))
    progress.update(0.92, "Summarising")

    active_st = st[st > integrated - 20] if st.size else st
    spread = float(np.percentile(active_st, 90) - np.percentile(active_st, 10)) if active_st.size > 2 else 0.0
    dr = _dr_estimate(xd, sr)

    m = min(len(mom), len(st))
    length = len(rms_series)

    def fit(arr):
        arr = np.asarray(arr, dtype=np.float64)
        if len(arr) >= length:
            return arr[:length]
        pad_value = arr[-1] if len(arr) else -120.0
        return np.concatenate([arr, np.full(length - len(arr), pad_value)])

    # Momentary/short-term blocks start at t; shift so values sit at block centres.
    mom_c = np.concatenate([np.full(min(2, length), mom[0] if len(mom) else -120.0), mom])
    st_c = np.concatenate([np.full(min(15, length), st[0] if len(st) else -120.0), st])
    series = TimeSeries(
        hop=hop / float(sr),
        momentary_lufs=fit(mom_c),
        short_term_lufs=fit(st_c),
        rms_db=fit(rms_series),
        peak_db=fit(peak_series),
        crest_db=fit(crest_series),
        correlation=fit(corr_series),
        centroid_hz=fit(centroid_series),
        transient_db=fit(trans_series),
    )
    _ = m

    result = AnalysisResult(
        sample_rate=sr, duration=duration, integrated_lufs=integrated, loudness_range_lu=lra,
        max_momentary_lufs=float(mom.max()) if len(mom) else -120.0,
        max_short_term_lufs=float(st.max()) if len(st) else -120.0,
        sample_peak_dbfs=sample_peak, true_peak_dbtp=true_peak, true_peak_per_channel=tp_per_ch,
        rms_dbfs=rms_dbfs, crest_factor_db=crest, peak_to_loudness_ratio=true_peak - integrated,
        dynamic_range_db=dr, short_term_spread_lu=spread, correlation=correlation,
        side_to_mid_db=side_to_mid, lf_correlation=lf_corr, lf_side_to_mid_db=lf_side_ratio,
        mono_fold_change_db=mono_change, dc_offset=dc, dc_offset_dbfs=dc_db, subsonic_ratio_db=subsonic,
        region_levels_db=prof["regions"], region_deviation_db=reg_dev,
        third_octave_db=[float(v) for v in prof["third_db"]],
        third_octave_deviation_db=[float(v) for v in third_dev],
        spectral_centroid_hz=prof["centroid"], low_frequency_buildup=bool(lf_buildup),
        high_frequency_excess=bool(hf_excess), intermittent_excess=inter,
        transient_count=int(len(peaks)), transient_density_per_s=float(len(peaks) / max(duration, 1e-9)),
        transient_intensity_db=t_intensity, transient_times=t_times, clipped_runs=clipped,
        clipping_suspected=clipped >= 5, leading_silence_s=lead, trailing_silence_s=trail,
        internal_silences=internal, abrupt_start=start_db > THRESHOLDS["abrupt_boundary_dbfs"],
        abrupt_end=end_db > THRESHOLDS["abrupt_boundary_dbfs"], series=series,
    )
    result.flags = build_flags(result)
    progress.update(1.0, "Analysis complete")
    return result


def _running_max(x: np.ndarray, win: int) -> np.ndarray:
    from scipy.ndimage import maximum_filter1d

    return maximum_filter1d(x, size=max(1, win), mode="nearest")


def _centroid_series(x: np.ndarray, sr: int, hop_s: float) -> np.ndarray:
    mono = 0.5 * (x[:, 0] + x[:, 1])
    hop = max(1, int(round(hop_s * sr)))
    nfft = int(2 ** math.ceil(math.log2(hop)))
    nframes = max(1, len(mono) // hop)
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    window = np.hanning(nfft)
    out = np.zeros(nframes)
    chunk = 1024
    padded = np.concatenate([mono, np.zeros(nfft)])
    for s in range(0, nframes, chunk):
        e = min(nframes, s + chunk)
        idx = (np.arange(s, e) * hop)[:, None] + np.arange(nfft)[None, :]
        spec = np.abs(np.fft.rfft(padded[idx] * window, axis=1)) ** 2
        tot = spec.sum(axis=1)
        out[s:e] = np.where(tot > 1e-12, (spec @ freqs) / np.maximum(tot, 1e-20), 0.0)
    # 1 s smoothing for a readable timeline
    win = max(1, int(1.0 / hop_s))
    return np.convolve(out, np.ones(win) / win, mode="same")


def _dr_estimate(x: np.ndarray, sr: int) -> float:
    """Block-based dynamic range estimate (3 s blocks, top 20 % RMS vs 2nd-highest peak)."""
    block = int(3 * sr)
    nblocks = x.shape[0] // block
    if nblocks < 2:
        rms = math.sqrt(float(np.mean(x ** 2)) * 2) + 1e-12
        return float(db(np.abs(x).max() / rms))
    values = []
    for ch in range(2):
        seg = x[: nblocks * block, ch].reshape(nblocks, block)
        rms = np.sqrt(2 * np.mean(seg ** 2, axis=1))
        peaks = np.sort(np.abs(seg).max(axis=1))
        top = np.sort(rms)[-max(1, int(round(nblocks * 0.2))):]
        loud_rms = math.sqrt(float(np.mean(top ** 2))) + 1e-12
        values.append(float(db(peaks[-2] / loud_rms)))
    return float(np.mean(values))


def build_flags(a: AnalysisResult) -> list[dict]:
    """Human-readable technical flags derived from the measurements."""
    flags = []

    def add(level, code, message):
        flags.append({"level": level, "code": code, "message": message})

    if a.clipping_suspected:
        add("warning", "clipping", f"{a.clipped_runs} flat-topped sample runs suggest clipping in the mix.")
    if a.true_peak_dbtp > 0.0:
        add("warning", "true_peak_over", f"True peak is {a.true_peak_dbtp:+.2f} dBTP (inter-sample overs).")
    if a.dc_offset_dbfs > THRESHOLDS["dc_offset_dbfs"]:
        add("info", "dc_offset", f"DC offset of {a.dc_offset_dbfs:.1f} dBFS detected.")
    if a.subsonic_ratio_db > THRESHOLDS["subsonic_ratio_db"]:
        add("info", "subsonic", f"Energy below 25 Hz is {a.subsonic_ratio_db:.1f} dB relative to total.")
    if a.correlation < THRESHOLDS["correlation_warn"]:
        add("warning", "phase", f"Overall stereo correlation is {a.correlation:+.2f}; check polarity/phase.")
    if a.lf_correlation < THRESHOLDS["lf_correlation_warn"]:
        add("warning", "lf_stereo", f"Low-frequency correlation below 120 Hz is {a.lf_correlation:+.2f}.")
    if a.low_frequency_buildup:
        add("info", "lf_buildup", "Low or low-mid energy is above the tonal tolerance corridor.")
    if a.high_frequency_excess:
        add("info", "hf_excess", "Upper-frequency energy is above the tonal tolerance corridor.")
    for item in a.intermittent_excess:
        add("info", "intermittent", f"Intermittent excess near {item['frequency_hz']:.0f} Hz "
                                    f"({item['fraction_of_time'] * 100:.1f}% of the time).")
    if a.crest_factor_db < THRESHOLDS["highly_compressed_crest_db"]:
        add("info", "compressed", f"Crest factor {a.crest_factor_db:.1f} dB: material is already dense.")
    if a.abrupt_start:
        add("info", "abrupt_start", "Audio starts abruptly (no fade-in or leading silence).")
    if a.abrupt_end:
        add("info", "abrupt_end", "Audio ends abruptly (no fade-out or trailing silence).")
    if a.internal_silences:
        add("info", "silence", f"{len(a.internal_silences)} internal silent gap(s) longer than 1 s.")
    return flags
