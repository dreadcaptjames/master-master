"""Whole-song dynamics mapping, passage classification and before/after comparison.

Passages are found from changes in short-term loudness and spectral
character. Their descriptors (quiet, loud, dense, dynamic, transient-heavy,
sustained, highly compressed) are relative to the song itself and are
descriptive only; they are not musical section labels.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Optional

import numpy as np

from .analysis import AnalysisResult, detect_transients, transient_envelope
from .filters import db, power_db

MIN_PASSAGE_S = 4.0
MAX_PASSAGE_S = 32.0

LIMITS = {
    "crest_loss_db": 3.0,          # localised crest-factor reduction considered excessive
    "transient_loss_db": 3.0,      # average reduction of onset strength
    "contrast_loss_lu": 3.0,       # shrink of loudness difference between passages
    "limiter_gr_db": 4.0,          # average limiter GR within a passage
    "compressor_gr_db": 4.0,
}


@dataclass
class Passage:
    index: int
    start: float
    end: float
    loudness_lufs: float
    rms_db: float
    crest_db: float
    transient_density: float
    transient_intensity_db: float
    centroid_hz: float
    loudness_spread_lu: float
    descriptors: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start

    def label(self) -> str:
        return ", ".join(self.descriptors) if self.descriptors else "Moderate"


@dataclass
class PassageComparison:
    index: int
    start: float
    end: float
    descriptors: list[str]
    loudness_change_lu: float
    rms_change_db: float
    crest_change_db: float
    transient_change_db: float
    centroid_change_pct: float
    compressor_gr_mean_db: float
    compressor_gr_max_db: float
    limiter_gr_mean_db: float
    limiter_gr_max_db: float
    flags: list[str] = field(default_factory=list)


def _segment_boundaries(series_st: np.ndarray, centroid: np.ndarray, hop: float, duration: float) -> list[float]:
    """Change-point segmentation on smoothed short-term loudness and centroid."""
    n = len(series_st)
    if duration <= MIN_PASSAGE_S * 1.5 or n < 4:
        return [0.0, duration]
    step = max(1, int(round(1.0 / hop)))
    st = series_st[::step].astype(float)
    ce = np.log2(np.maximum(centroid[::step].astype(float), 20.0))
    st = np.maximum(st, -60.0)
    m = len(st)
    min_len = int(MIN_PASSAGE_S)
    max_len = int(MAX_PASSAGE_S)
    # Novelty: difference between means of the following and preceding 3 s
    w = 3
    novelty = np.zeros(m)
    for i in range(w, m - w):
        dl = abs(st[i:i + w].mean() - st[i - w:i].mean())
        dc = abs(ce[i:i + w].mean() - ce[i - w:i].mean())
        novelty[i] = dl / 3.0 + dc / 0.5
    bounds = [0]
    order = np.argsort(-novelty)
    chosen = []
    for i in order:
        if novelty[i] < 1.0:
            break
        if i < min_len or m - i < min_len:
            continue
        if all(abs(i - c) >= min_len for c in chosen):
            chosen.append(int(i))
    bounds.extend(sorted(chosen))
    bounds.append(m)
    # Split overly long passages evenly
    final = [bounds[0]]
    for a, b in zip(bounds[:-1], bounds[1:]):
        length = b - a
        if length > max_len:
            parts = int(math.ceil(length / max_len))
            for k in range(1, parts):
                final.append(a + int(round(k * length / parts)))
        final.append(b)
    times = [min(duration, f * step * hop) for f in final]
    times[-1] = duration
    return times


def find_passages(analysis: AnalysisResult) -> list[Passage]:
    s = analysis.series
    bounds = _segment_boundaries(s.short_term_lufs, s.centroid_hz, s.hop, analysis.duration)
    passages = []
    t_times = analysis.transient_times
    for idx, (a, b) in enumerate(zip(bounds[:-1], bounds[1:])):
        i0, i1 = int(a / s.hop), max(int(a / s.hop) + 1, int(b / s.hop))
        mom = s.momentary_lufs[i0:i1]
        rms = s.rms_db[i0:i1]
        peak = s.peak_db[i0:i1]
        energy = 10 ** (rms / 10.0)
        rms_val = float(power_db(energy.mean() + 1e-20))
        loud_val = float(power_db(np.mean(10 ** (np.maximum(mom, -90) / 10.0)) + 1e-20))
        active = mom[mom > -60]
        spread = float(np.percentile(active, 90) - np.percentile(active, 10)) if active.size > 3 else 0.0
        count = int(np.sum((t_times >= a) & (t_times < b)))
        trans = s.transient_db[i0:i1]
        intensity = float(np.mean(np.sort(trans)[-max(1, len(trans) // 5):])) if len(trans) else 0.0
        passages.append(Passage(
            index=idx, start=float(a), end=float(b), loudness_lufs=loud_val, rms_db=rms_val,
            crest_db=float(peak.max() - rms_val) if len(peak) else 0.0,
            transient_density=count / max(b - a, 1e-9), transient_intensity_db=intensity,
            centroid_hz=float(np.mean(s.centroid_hz[i0:i1])) if i1 > i0 else 0.0,
            loudness_spread_lu=spread,
        ))
    classify_passages(passages)
    return passages


def classify_passages(passages: list[Passage]) -> None:
    if not passages:
        return
    loud = np.array([p.loudness_lufs for p in passages])
    crest = np.array([p.crest_db for p in passages])
    dens = np.array([p.transient_density for p in passages])
    weights = np.array([p.duration for p in passages])
    med_loud = float(np.average(loud, weights=weights))
    med_crest = float(np.median(crest))
    med_dens = float(np.median(dens))
    for p in passages:
        d = []
        if p.loudness_lufs < med_loud - 4.0:
            d.append("Quiet")
        elif p.loudness_lufs > med_loud + 1.5 or (len(passages) > 1 and p.loudness_lufs >= loud.max() - 1.0
                                                    and p.loudness_lufs > med_loud):
            d.append("Loud")
        if (p.crest_db < med_crest - 1.0 and p.loudness_lufs >= med_loud - 1.0
                and p.transient_density <= med_dens):
            d.append("Dense")
        if p.loudness_spread_lu > 7.0 or p.crest_db > med_crest + 3.0:
            d.append("Dynamic")
        if p.transient_density > max(1.5 * med_dens, 2.0) and p.transient_intensity_db > 8.0:
            d.append("Transient-heavy")
        elif p.transient_density < max(0.5 * med_dens, 1.0) and p.loudness_spread_lu < 6.5:
            d.append("Sustained")
        if p.crest_db < 8.0 and p.loudness_lufs > -60:
            d.append("Highly compressed")
        p.descriptors = d


def event_strengths(x: np.ndarray, sr: int, times: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Onset strength (dB) of ``x`` at the given times (from the original)."""
    strength, frame_s = transient_envelope(x, sr)
    idx = np.clip((np.asarray(times) / frame_s).astype(int), 0, len(strength) - 1)
    # take the local maximum within +-3 ms to tolerate small alignment shifts
    out = np.empty(len(idx))
    for k, i in enumerate(idx):
        out[k] = strength[max(0, i - 3): i + 4].max() if len(strength) else 0.0
    return out, strength


def compare_passages(passages: list[Passage], before: AnalysisResult, after: AnalysisResult,
                     before_audio: np.ndarray, after_audio: np.ndarray, sr: int,
                     comp_gr: Optional[np.ndarray], limiter_gr: Optional[np.ndarray],
                     gr_hop: float) -> tuple[list[PassageComparison], dict]:
    """Measure localised changes per passage and flag excessive dynamic loss."""
    times = before.transient_times
    s_before, _ = event_strengths(before_audio, sr, times)
    s_after, _ = event_strengths(after_audio, sr, times)
    hop = before.series.hop
    comps = []
    for p in passages:
        i0, i1 = int(p.start / hop), max(int(p.start / hop) + 1, int(p.end / hop))

        def seg(series):
            return np.asarray(series[i0:i1], dtype=float)

        def energy_db(arr):
            return float(power_db(np.mean(10 ** (np.maximum(arr, -90) / 10.0)) + 1e-20))

        rb, ra = energy_db(seg(before.series.rms_db)), energy_db(seg(after.series.rms_db))
        lb, la = energy_db(seg(before.series.momentary_lufs)), energy_db(seg(after.series.momentary_lufs))
        cb = float(seg(before.series.peak_db).max() - rb) if i1 > i0 else 0.0
        ca = float(seg(after.series.peak_db).max() - ra) if i1 > i0 else 0.0
        mask = (times >= p.start) & (times < p.end)
        tchange = float(np.mean(s_after[mask] - s_before[mask])) if mask.any() else 0.0
        centb = float(np.mean(seg(before.series.centroid_hz))) or 1.0
        centa = float(np.mean(seg(after.series.centroid_hz)))

        def gr_stats(gr):
            if gr is None or len(gr) == 0:
                return 0.0, 0.0
            g0, g1 = int(p.start / gr_hop), max(int(p.start / gr_hop) + 1, int(p.end / gr_hop))
            part = np.asarray(gr[g0:g1])
            return (float(part.mean()), float(part.max())) if part.size else (0.0, 0.0)

        cm, cx = gr_stats(comp_gr)
        lm, lx = gr_stats(limiter_gr)
        flags = []
        crest_change = ca - cb
        if crest_change < -LIMITS["crest_loss_db"]:
            flags.append(f"Crest factor reduced by {-crest_change:.1f} dB")
        if tchange < -LIMITS["transient_loss_db"]:
            flags.append(f"Transient strength reduced by {-tchange:.1f} dB")
        if lm > LIMITS["limiter_gr_db"]:
            flags.append(f"Average limiter reduction {lm:.1f} dB")
        if cm > LIMITS["compressor_gr_db"]:
            flags.append(f"Average compressor reduction {cm:.1f} dB")
        comps.append(PassageComparison(
            index=p.index, start=p.start, end=p.end, descriptors=list(p.descriptors),
            loudness_change_lu=la - lb, rms_change_db=ra - rb, crest_change_db=crest_change,
            transient_change_db=tchange, centroid_change_pct=100.0 * (centa - centb) / centb,
            compressor_gr_mean_db=cm, compressor_gr_max_db=cx, limiter_gr_mean_db=lm, limiter_gr_max_db=lx,
            flags=flags,
        ))
    summary = summarize_comparison(passages, comps, s_before, s_after)
    return comps, summary


def summarize_comparison(passages, comps, s_before, s_after) -> dict:
    if not comps:
        return {}
    loud_before = np.array([p.loudness_lufs for p in passages])
    loud_after = loud_before + np.array([c.loudness_change_lu for c in comps])
    contrast_before = float(loud_before.max() - loud_before.min()) if len(loud_before) > 1 else 0.0
    contrast_after = float(loud_after.max() - loud_after.min()) if len(loud_after) > 1 else 0.0
    transient_change = float(np.mean(s_after - s_before)) if len(s_before) else 0.0
    worst_transient = min((c.transient_change_db for c in comps), default=0.0)
    worst_crest = min((c.crest_change_db for c in comps), default=0.0)
    flagged = [c.index for c in comps if c.flags]
    out = {
        "contrast_before_lu": contrast_before,
        "contrast_after_lu": contrast_after,
        "contrast_change_lu": contrast_after - contrast_before,
        "transient_change_db": transient_change,
        "worst_passage_transient_change_db": worst_transient,
        "worst_passage_crest_change_db": worst_crest,
        "flagged_passages": flagged,
    }
    if contrast_after - contrast_before < -LIMITS["contrast_loss_lu"]:
        out["contrast_warning"] = (f"Loudness contrast between passages reduced from {contrast_before:.1f} "
                                   f"to {contrast_after:.1f} LU.")
    return out


def passages_to_dicts(passages: list[Passage]) -> list[dict]:
    out = []
    for p in passages:
        d = asdict(p)
        d["label"] = p.label()
        out.append({k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()})
    return out


def comparisons_to_dicts(comps: list[PassageComparison]) -> list[dict]:
    return [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(c).items()} for c in comps]


__all__ = ["Passage", "PassageComparison", "find_passages", "classify_passages", "compare_passages",
           "event_strengths", "passages_to_dicts", "comparisons_to_dicts", "LIMITS", "detect_transients", "db"]
