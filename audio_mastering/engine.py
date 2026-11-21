"""Mastering decision engine and processing chain.

``master()`` turns an analysed recording plus user intent into a rendered
master. Each stage records whether it was applied, bypassed, partially
applied, flagged or failed, together with the measurements that drove the
decision and the parameters used. Processing is conservative: stages run
only when analysis justifies them.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Optional

import numpy as np

from . import compression, dynamics, enhancement, equalization, filters, limiting, loudness, stereo
from .analysis import REGIONS, THRESHOLDS, AnalysisResult, analyze, spectral_profile
from .jobs import Progress, null_progress

# --------------------------------------------------------------------------- settings

STATUS_APPLIED = "applied"
STATUS_BYPASSED = "bypassed"
STATUS_PARTIAL = "partial"
STATUS_FLAGGED = "flagged"
STATUS_FAILED = "failed"
STATUS_PENDING = "pending"

CHAIN_GROUPS = [
    ("cleanup", "Analysis & Cleanup"),
    ("tonal", "Tonal Correction"),
    ("dynamics", "Dynamic Control"),
    ("frequency", "Frequency-Dependent Control"),
    ("enhancement", "Enhancement"),
    ("limiting", "Limiting"),
    ("qc", "Quality Verification"),
    ("export", "Export"),
]


@dataclass
class MasteringSettings:
    """User intent. Percent values are 0-100; tonal character is -100..+100."""

    profile: str = "Balanced"
    target_lufs: float = -13.0
    true_peak_ceiling: float = -1.0
    max_limiter_gr: float = 4.5
    compression_strength: float = 50.0
    reference_influence: float = 50.0
    tonal_character: float = 0.0
    tonal_correction: bool = True
    dynamic_eq: bool = True
    multiband: bool = True
    lf_stereo: bool = True
    harmonic_enhancement: bool = False
    enhancement_amount: float = 25.0
    adaptive_revisions: bool = True
    generate_candidates: bool = True
    # Internal values adjusted only by adaptive revisions
    tonal_correction_scale: float = 1.0
    ceiling_margin_db: float = 0.0

    def copy(self, **changes) -> "MasteringSettings":
        new = copy.deepcopy(self)
        for k, v in changes.items():
            setattr(new, k, v)
        return new

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "MasteringSettings":
        names = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in names}
        obj = cls(**clean)
        obj.clamp()
        return obj

    def clamp(self) -> None:
        r = SLIDER_RANGES
        for name, (lo, hi, _default, _unit) in r.items():
            setattr(self, name, float(min(hi, max(lo, float(getattr(self, name))))))
        self.tonal_correction_scale = float(min(1.0, max(0.0, self.tonal_correction_scale)))
        self.ceiling_margin_db = float(min(1.0, max(0.0, self.ceiling_margin_db)))


# name: (min, max, default, unit)
SLIDER_RANGES = {
    "target_lufs": (-20.0, -6.0, -13.0, "LUFS"),
    "true_peak_ceiling": (-3.0, -0.1, -1.0, "dBTP"),
    "max_limiter_gr": (0.0, 10.0, 4.5, "dB"),
    "compression_strength": (0.0, 100.0, 50.0, "%"),
    "reference_influence": (0.0, 100.0, 50.0, "%"),
    "tonal_character": (-100.0, 100.0, 0.0, ""),
    "enhancement_amount": (0.0, 100.0, 25.0, "%"),
}

PROFILES: dict[str, dict] = {
    "Dynamic": {"target_lufs": -15.0, "true_peak_ceiling": -1.0, "max_limiter_gr": 3.0, "compression_strength": 30.0},
    "Balanced": {"target_lufs": -13.0, "true_peak_ceiling": -1.0, "max_limiter_gr": 4.5, "compression_strength": 50.0},
    "Loud": {"target_lufs": -10.0, "true_peak_ceiling": -1.0, "max_limiter_gr": 7.0, "compression_strength": 70.0},
}


def settings_for_profile(name: str, base: Optional[MasteringSettings] = None) -> MasteringSettings:
    s = (base or MasteringSettings()).copy()
    s.profile = name
    for k, v in PROFILES.get(name, {}).items():
        setattr(s, k, v)
    return s


# --------------------------------------------------------------------------- records


@dataclass
class StageRecord:
    key: str
    name: str
    group: str
    status: str
    summary: str
    reasons: list[str] = field(default_factory=list)
    measurements: dict = field(default_factory=dict)
    parameters: dict = field(default_factory=dict)
    duration_s: float = 0.0

    def to_dict(self) -> dict:
        from .analysis import _jsonable

        return _jsonable(asdict(self))


@dataclass
class MasterResult:
    label: str
    settings: MasteringSettings
    audio: np.ndarray                    # float32 (frames, 2)
    sample_rate: int
    stages: list[StageRecord]
    analysis: AnalysisResult
    limiter: dict
    compressor_gr: np.ndarray            # dB, 10 ms hop
    limiter_gr: np.ndarray               # dB, 10 ms hop
    gr_hop: float
    passage_comparison: list[dynamics.PassageComparison]
    passage_summary: dict
    tonal_difference: dict               # region -> dB (normalised spectra)
    third_octave_difference: list[float]
    metrics: dict
    warnings: list[str]
    render_seconds: float
    created: float = field(default_factory=time.time)
    score: Optional[dict] = None
    revisions: list = field(default_factory=list)

    def stage(self, key: str) -> Optional[StageRecord]:
        return next((s for s in self.stages if s.key == key), None)

    def summary(self) -> dict:
        from .analysis import _jsonable

        return _jsonable({
            "label": self.label,
            "settings": self.settings.to_dict(),
            "metrics": self.metrics,
            "limiter": self.limiter,
            "stages": [s.to_dict() for s in self.stages],
            "passage_comparison": dynamics.comparisons_to_dicts(self.passage_comparison),
            "passage_summary": self.passage_summary,
            "tonal_difference_db": self.tonal_difference,
            "warnings": self.warnings,
            "render_seconds": round(self.render_seconds, 2),
            "score": self.score,
            "revisions": [r.to_dict() if hasattr(r, "to_dict") else r for r in self.revisions],
            "gain_reduction_history": {
                "hop_seconds": self.gr_hop,
                "compressor_db": _downsample(self.compressor_gr),
                "limiter_db": _downsample(self.limiter_gr),
            },
        })


def _downsample(arr: np.ndarray, max_points: int = 800) -> list[float]:
    arr = np.asarray(arr, dtype=float)
    if arr.size == 0:
        return []
    step = max(1, int(math.ceil(len(arr) / max_points)))
    n = (len(arr) // step) * step
    out = arr[:n].reshape(-1, step).max(axis=1) if n else arr
    return [round(float(v), 2) for v in out]


# --------------------------------------------------------------------------- cache


class StageCache:
    """Caches the output of the deterministic pre-dynamics chain.

    Candidates and revisions that share the same cleanup/EQ decisions reuse
    the result instead of recomputing it. Thread-safe (candidates may render
    in parallel).
    """

    def __init__(self, max_items: int = 2):
        import threading

        self.max_items = max_items
        self._items: dict[str, np.ndarray] = {}
        self._models: dict[str, object] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[np.ndarray]:
        with self._lock:
            return self._items.get(key)

    def put(self, key: str, value: np.ndarray) -> None:
        with self._lock:
            if key in self._items:
                return
            while len(self._items) >= self.max_items:
                old = next(iter(self._items))
                self._items.pop(old)
                self._models.pop(old, None)
            self._items[key] = value

    def get_model(self, key: str):
        with self._lock:
            return self._models.get(key)

    def put_model(self, key: str, model) -> None:
        with self._lock:
            if key in self._items:
                self._models[key] = model

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._models.clear()


def _key(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- main


@dataclass
class ReferenceTrack:
    audio: np.ndarray
    sample_rate: int
    name: str = "reference"
    analysis: Optional[AnalysisResult] = None


def master(source: np.ndarray, sr: int, settings: MasteringSettings, source_analysis: AnalysisResult,
           reference: Optional[ReferenceTrack] = None, label: str = "Master",
           progress: Optional[Progress] = None, cache: Optional[StageCache] = None,
           passages: Optional[list] = None) -> MasterResult:
    """Run the complete mastering chain on ``source`` (never modified)."""
    progress = progress or null_progress()
    t_start = time.time()
    settings = settings.copy()
    settings.clamp()
    a = source_analysis
    stages: list[StageRecord] = []
    warnings: list[str] = []
    x = np.asarray(source, dtype=np.float64)
    if passages is None:
        passages = dynamics.find_passages(a)

    # ------------------------------------------------------------------ cleanup
    progress.update(0.01, "Cleanup")
    dc_needed = a.dc_offset_dbfs > THRESHOLDS["dc_offset_dbfs"]
    sub_needed = a.subsonic_ratio_db > THRESHOLDS["subsonic_ratio_db"]
    sub_order = 4 if a.subsonic_ratio_db > THRESHOLDS["subsonic_ratio_db"] + 6 else 2
    sub_fc = 22.0

    tonal_curve, tonal_reasons = equalization.plan_tonal_correction(
        {k: v * settings.tonal_correction_scale for k, v in a.region_deviation_db.items()})
    use_ref = reference is not None and settings.reference_influence > 0
    ref_curve, ref_info = (None, {})
    if use_ref:
        ref_curve, ref_info = equalization.plan_reference_match(
            x, reference.audio, sr, reference.sample_rate, settings.reference_influence / 100.0)
    character = settings.tonal_character / 100.0

    pre_key = _key(dc_needed, sub_needed, sub_order, settings.tonal_correction and not use_ref,
                   tonal_curve.to_dict(), ref_curve.to_dict() if ref_curve else None, round(character, 4),
                   x.shape, float(x[:: max(1, len(x) // 4096)].sum()))
    cached = cache.get(pre_key) if cache is not None else None

    # DC
    t0 = time.time()
    if dc_needed:
        if cached is None:
            x = x - np.mean(x, axis=0, keepdims=True)
        stages.append(StageRecord("dc", "DC Offset Correction", "cleanup", STATUS_APPLIED,
                                  f"Removed DC offset of {a.dc_offset_dbfs:.1f} dBFS.",
                                  [f"DC above {THRESHOLDS['dc_offset_dbfs']:.0f} dBFS threshold"],
                                  {"dc_offset": a.dc_offset, "dc_offset_dbfs": a.dc_offset_dbfs},
                                  {"method": "per-channel mean removal"}, time.time() - t0))
    else:
        stages.append(StageRecord("dc", "DC Offset Correction", "cleanup", STATUS_BYPASSED,
                                  "No meaningful DC offset.", [],
                                  {"dc_offset_dbfs": a.dc_offset_dbfs},
                                  {"threshold_dbfs": THRESHOLDS["dc_offset_dbfs"]}))
    # Subsonic
    t0 = time.time()
    if sub_needed:
        if cached is None:
            x = filters.apply_sos(filters.butter_highpass(sub_fc, sr, sub_order), x)
        stages.append(StageRecord("subsonic", "Subsonic Filter", "cleanup", STATUS_APPLIED,
                                  f"High-pass at {sub_fc:.0f} Hz ({sub_order * 6} dB/oct).",
                                  [f"Energy below 25 Hz is {a.subsonic_ratio_db:.1f} dB relative to total "
                                   f"(threshold {THRESHOLDS['subsonic_ratio_db']:.0f} dB)"],
                                  {"subsonic_ratio_db": a.subsonic_ratio_db},
                                  {"cutoff_hz": sub_fc, "order": sub_order}, time.time() - t0))
    else:
        stages.append(StageRecord("subsonic", "Subsonic Filter", "cleanup", STATUS_BYPASSED,
                                  "Subsonic energy is low; no filtering needed.", [],
                                  {"subsonic_ratio_db": a.subsonic_ratio_db},
                                  {"threshold_db": THRESHOLDS["subsonic_ratio_db"]}))
    progress.update(0.08, "Tonal correction")

    # ------------------------------------------------------------------ tonal
    t0 = time.time()
    if not settings.tonal_correction:
        stages.append(StageRecord("tonal_eq", "Tonal Equalization", "tonal", STATUS_BYPASSED,
                                  "Disabled in processing options.", [], {"region_deviation_db": a.region_deviation_db}))
    elif use_ref:
        stages.append(StageRecord("tonal_eq", "Tonal Equalization", "tonal", STATUS_BYPASSED,
                                  "Reference supplied: reference-based EQ is used instead.", [],
                                  {"region_deviation_db": a.region_deviation_db}))
    elif tonal_curve.is_neutral:
        stages.append(StageRecord("tonal_eq", "Tonal Equalization", "tonal", STATUS_BYPASSED,
                                  "Tonal balance is within tolerance.", [],
                                  {"region_deviation_db": a.region_deviation_db},
                                  {"tolerance_db": THRESHOLDS["tonal_tolerance_db"]}))
    else:
        if cached is None:
            x = tonal_curve.apply(x, sr)
        stages.append(StageRecord("tonal_eq", "Tonal Equalization", "tonal", STATUS_APPLIED,
                                  f"Broad correction, largest change {tonal_curve.max_abs_gain():.1f} dB.",
                                  [f"{k}: {v}" for k, v in tonal_reasons.items()],
                                  {"region_deviation_db": a.region_deviation_db},
                                  {"curve_db": tonal_curve.to_dict(), "scale": settings.tonal_correction_scale,
                                   "max_correction_db": equalization.TONAL_MAX_CORRECTION_DB},
                                  time.time() - t0))
    t0 = time.time()
    if use_ref and ref_curve is not None and not ref_curve.is_neutral:
        if cached is None:
            x = ref_curve.apply(x, sr)
        stages.append(StageRecord("reference_eq", "Reference EQ", "tonal", STATUS_APPLIED,
                                  f"Moved {settings.reference_influence:.0f}% toward '{reference.name}' "
                                  f"(largest change {ref_curve.max_abs_gain():.1f} dB).",
                                  ["Bounded broad-band adjustment toward the reference's relative spectrum"],
                                  ref_info, {"curve_db": ref_curve.to_dict(), "influence_pct": settings.reference_influence,
                                             "max_difference_db": equalization.REFERENCE_MAX_CORRECTION_DB},
                                  time.time() - t0))
    else:
        why = ("No reference track loaded." if reference is None else
               "Reference influence is 0%." if settings.reference_influence <= 0 else
               "Reference and mix are already tonally similar.")
        stages.append(StageRecord("reference_eq", "Reference EQ", "tonal", STATUS_BYPASSED, why, [], ref_info))
    t0 = time.time()
    if abs(character) > 1e-6:
        if cached is None:
            x = equalization.apply_tonal_character(x, sr, character)
        direction = "brighter" if character > 0 else "warmer"
        hf = equalization.CHARACTER_HF_DB * character
        lf = -equalization.CHARACTER_LF_DB * character
        stages.append(StageRecord("character", "Tonal Character", "tonal", STATUS_APPLIED,
                                  f"{abs(settings.tonal_character):.0f}% {direction}.",
                                  ["User-selected tonal character"], {},
                                  {"high_shelf_db": round(hf, 2), "high_shelf_hz": equalization.CHARACTER_HF_FREQ,
                                   "low_shelf_db": round(lf, 2), "low_shelf_hz": equalization.CHARACTER_LF_FREQ},
                                  time.time() - t0))
    else:
        stages.append(StageRecord("character", "Tonal Character", "tonal", STATUS_BYPASSED,
                                  "Neutral position: stage fully bypassed.", []))
    if cached is not None:
        x = cached.copy()
    elif cache is not None:
        cache.put(pre_key, x.copy())
    # Limiter-load estimate used to plan compression; depends only on the pre-dynamics signal.
    load_model = cache.get_model(pre_key) if cache is not None else None
    if load_model is None:
        load_model = limiting.LimiterModel(x, sr, limiting.LimiterSettings(ceiling_dbtp=settings.true_peak_ceiling))
        load_model.x = None  # keep only detection data
        if cache is not None:
            cache.put_model(pre_key, load_model)
    progress.update(0.2, "Frequency-dependent control")

    # ------------------------------------------------------------------ dynamic EQ
    t0 = time.time()
    if settings.dynamic_eq and a.intermittent_excess:
        bands = [equalization.DynamicBand(frequency_hz=e["frequency_hz"], q=2.0, threshold_db=6.0,
                                          ratio=2.5, max_cut_db=3.0) for e in a.intermittent_excess[:3]]
        x, deq_gr, _ = equalization.dynamic_eq(x, sr, bands, progress.sub(0.2, 0.3))
        activity = [float(np.mean(g > 0.5)) for g in deq_gr]
        maxes = [float(g.max()) if len(g) else 0.0 for g in deq_gr]
        stages.append(StageRecord(
            "dynamic_eq", "Dynamic EQ", "frequency", STATUS_APPLIED if max(maxes, default=0) > 0.3 else STATUS_PARTIAL,
            f"{len(bands)} band(s) controlled only when they protrude.",
            [f"Intermittent excess near {e['frequency_hz']:.0f} Hz for {e['fraction_of_time'] * 100:.1f}% of the time"
             for e in a.intermittent_excess[:3]],
            {"intermittent_excess": a.intermittent_excess,
             "active_fraction": [round(v, 3) for v in activity], "max_cut_db": [round(v, 2) for v in maxes]},
            {"bands": [b.to_dict() for b in bands]}, time.time() - t0))
    else:
        why = "Disabled in processing options." if not settings.dynamic_eq else "No intermittent spectral excess detected."
        stages.append(StageRecord("dynamic_eq", "Dynamic EQ", "frequency", STATUS_BYPASSED, why))
    progress.update(0.3, "Multiband dynamics")

    # ------------------------------------------------------------------ multiband
    strength = settings.compression_strength / 100.0
    t0 = time.time()
    mb_plan, mb_meas = plan_multiband(x, sr, strength) if (settings.multiband and strength > 0) else ([], {})
    if mb_plan and any(c is not None for c in mb_plan):
        crossovers = [120.0, 5000.0]
        x, mb_gr = compression.multiband_compress(x, sr, crossovers, mb_plan)
        names = ["Low (<120 Hz)", "Mid (120 Hz-5 kHz)", "High (>5 kHz)"]
        stages.append(StageRecord(
            "multiband", "Multiband Dynamics", "frequency", STATUS_APPLIED,
            "Selective band control: " + ", ".join(n for n, c in zip(names, mb_plan) if c is not None) + ".",
            mb_meas.get("reasons", []), {k: v for k, v in mb_meas.items() if k != "reasons"},
            {"crossovers_hz": crossovers,
             "bands": {n: (c.to_dict() if c else "bypassed") for n, c in zip(names, mb_plan)},
             "max_gain_reduction_db": [round(float(g.max()), 2) if len(g) else 0 for g in mb_gr]},
            time.time() - t0))
    else:
        why = ("Disabled in processing options." if not settings.multiband else
               "Compression strength is 0%." if strength <= 0 else
               "Band dynamics are consistent with the full-band signal.")
        stages.append(StageRecord("multiband", "Multiband Dynamics", "frequency", STATUS_BYPASSED, why, [],
                                  {k: v for k, v in mb_meas.items() if k != "reasons"}))
    progress.update(0.4, "Broadband compression")

    # ------------------------------------------------------------------ compression
    t0 = time.time()
    comp_cfg, comp_meas, comp_reasons, comp_why = plan_compression(x, sr, a, settings, load_model)
    comp_gr = np.zeros(max(1, int(x.shape[0] / sr * 100)))
    if comp_cfg is not None:
        x, comp_gr = compression.compress(x, sr, comp_cfg)
        active = comp_gr[comp_gr > 0.05]
        comp_meas.update({"gain_reduction_max_db": float(comp_gr.max()),
                          "gain_reduction_mean_when_active_db": float(active.mean()) if active.size else 0.0,
                          "fraction_of_time_active": float(np.mean(comp_gr > 0.5))})
        stages.append(StageRecord("compressor", "Broadband Compression", "dynamics", STATUS_APPLIED,
                                  f"{comp_cfg.ratio:.2f}:1, threshold {comp_cfg.threshold_db:.1f} dB, "
                                  f"attack {comp_cfg.attack_ms:.0f} ms (transients preserved).",
                                  comp_reasons, comp_meas, comp_cfg.to_dict(), time.time() - t0))
    else:
        stages.append(StageRecord("compressor", "Broadband Compression", "dynamics", STATUS_BYPASSED,
                                  comp_why, comp_reasons, comp_meas))
    progress.update(0.5, "Low-frequency stereo")

    # ------------------------------------------------------------------ LF stereo
    t0 = time.time()
    lf_needed = (a.lf_correlation < THRESHOLDS["lf_correlation_warn"]
                 or a.lf_side_to_mid_db > THRESHOLDS["lf_side_ratio_warn_db"])
    if settings.lf_stereo and lf_needed:
        amount = 0.8 if a.lf_correlation < 0.0 else 0.5
        x = stereo.stabilize_low_frequencies(x, sr, 100.0, amount)
        stages.append(StageRecord("lf_stereo", "Low-Frequency Stereo Stabilization", "frequency", STATUS_APPLIED,
                                  f"Side content below 100 Hz reduced by {amount * 100:.0f}%.",
                                  [f"LF correlation {a.lf_correlation:+.2f} (warn below {THRESHOLDS['lf_correlation_warn']})",
                                   f"LF side/mid {a.lf_side_to_mid_db:.1f} dB (warn above {THRESHOLDS['lf_side_ratio_warn_db']} dB)"],
                                  {"lf_correlation": a.lf_correlation, "lf_side_to_mid_db": a.lf_side_to_mid_db},
                                  {"cutoff_hz": 100.0, "side_reduction": amount}, time.time() - t0))
    else:
        why = "Disabled in processing options." if not settings.lf_stereo else "Low frequencies are mono-compatible."
        stages.append(StageRecord("lf_stereo", "Low-Frequency Stereo Stabilization", "frequency", STATUS_BYPASSED,
                                  why, [], {"lf_correlation": a.lf_correlation, "lf_side_to_mid_db": a.lf_side_to_mid_db}))

    # ------------------------------------------------------------------ enhancement
    t0 = time.time()
    if settings.harmonic_enhancement and settings.enhancement_amount > 0:
        x = enhancement.harmonic_enhance(x, sr, settings.enhancement_amount / 100.0)
        stages.append(StageRecord("enhancement", "Harmonic Enhancement", "enhancement", STATUS_APPLIED,
                                  f"Subtle saturation above 150 Hz at {settings.enhancement_amount:.0f}%.",
                                  ["Explicitly enabled by the user"], {},
                                  {"amount_pct": settings.enhancement_amount, "oversampling": 2,
                                   "max_drive": enhancement.MAX_DRIVE, "max_blend": enhancement.MAX_MIX},
                                  time.time() - t0))
    else:
        stages.append(StageRecord("enhancement", "Harmonic Enhancement", "enhancement", STATUS_BYPASSED,
                                  "Not enabled (applied only with explicit permission)."))
    progress.update(0.55, "True-peak limiting")

    # ------------------------------------------------------------------ limiter
    t0 = time.time()
    lim_settings = limiting.LimiterSettings(ceiling_dbtp=settings.true_peak_ceiling - settings.ceiling_margin_db)
    lim = limiting.limit_to_target(x, sr, settings.target_lufs, settings.max_limiter_gr, lim_settings,
                                   progress.sub(0.55, 0.75))
    x = lim.audio
    lim_summary = lim.summary()
    lim_status = STATUS_APPLIED if lim.target_reached else STATUS_PARTIAL
    lim_reasons = [f"Input gain {lim.input_gain_db:+.2f} dB toward {settings.target_lufs:.1f} LUFS"]
    lim_reasons += lim.notes
    if not lim.target_reached:
        warnings.append(f"Target loudness not reached: {lim.achieved_lufs:.1f} LUFS "
                        f"(target {settings.target_lufs:.1f}). Reaching it would need more than "
                        f"{settings.max_limiter_gr:.1f} dB of limiting.")
    stages.append(StageRecord("limiter", "True-Peak Limiter", "limiting", lim_status,
                              f"{lim.achieved_lufs:.1f} LUFS, {lim.achieved_true_peak:.2f} dBTP, "
                              f"peak reduction {lim.gr_peak_db:.1f} dB.",
                              lim_reasons, lim_summary, lim_settings.to_dict() | {"max_gain_reduction_db": settings.max_limiter_gr,
                                                                                   "oversampling": 4, "stereo_linked": True},
                              time.time() - t0))
    out = x.astype(np.float32)
    del x
    progress.update(0.78, "Analysing the master")

    # ------------------------------------------------------------------ verification
    t0 = time.time()
    after = analyze(out, sr, progress.sub(0.78, 0.93), detect_intermittent=False)
    comps, psummary = dynamics.compare_passages(passages, a, after, source, out, sr, comp_gr, lim.gr_db, 0.01)
    src_prof = {"regions": a.region_levels_db, "third": a.third_octave_db}
    tonal_diff = {name: round(after.region_levels_db[name] - src_prof["regions"][name], 3) for name, _, _ in REGIONS}
    third_diff = [round(b - c, 3) for b, c in zip(after.third_octave_db, src_prof["third"])]
    for c in comps:
        for f in c.flags:
            warnings.append(f"{c.start:.1f}-{c.end:.1f} s: {f}")
    if "contrast_warning" in psummary:
        warnings.append(psummary["contrast_warning"])

    intended = intended_region_change(sr, tonal_curve if (settings.tonal_correction and not use_ref) else None,
                                      ref_curve if use_ref else None, character)
    metrics = compute_metrics(a, after, lim, comp_gr, psummary, tonal_diff, settings, reference, intended)
    qc_ok, qc_items = internal_checks(out, source, sr, after, settings)
    stages.append(StageRecord("qc", "Quality Verification", "qc",
                              STATUS_APPLIED if qc_ok and not warnings else (STATUS_FLAGGED if qc_ok else STATUS_FAILED),
                              "Internal render verified." if qc_ok else "Internal verification failed.",
                              [i["message"] for i in qc_items if not i["passed"]] + warnings[:8],
                              {"checks": qc_items}, {}, time.time() - t0))
    stages.append(StageRecord("export", "Export", "export", STATUS_PENDING,
                              "Not exported yet. Exported files are re-opened and verified."))
    progress.update(1.0, "Render complete")
    return MasterResult(
        label=label, settings=settings, audio=out, sample_rate=sr, stages=stages, analysis=after,
        limiter=lim_summary, compressor_gr=comp_gr, limiter_gr=lim.gr_db, gr_hop=0.01,
        passage_comparison=comps, passage_summary=psummary, tonal_difference=tonal_diff,
        third_octave_difference=third_diff, metrics=metrics, warnings=warnings,
        render_seconds=time.time() - t_start,
    )


# --------------------------------------------------------------------------- planning helpers


def plan_compression(x: np.ndarray, sr: int, a: AnalysisResult, s: MasteringSettings,
                     load_model: Optional[limiting.LimiterModel] = None):
    """Decide whether broadband compression is justified and with what settings."""
    strength = s.compression_strength / 100.0
    meas = {"crest_factor_db": a.crest_factor_db, "peak_to_loudness_ratio": a.peak_to_loudness_ratio,
            "short_term_spread_lu": a.short_term_spread_lu, "integrated_lufs": a.integrated_lufs,
            "target_lufs": s.target_lufs}
    if strength <= 0:
        return None, meas, [], "Compression strength is 0%."
    if a.crest_factor_db < THRESHOLDS["highly_compressed_crest_db"]:
        return None, meas, [f"Crest factor {a.crest_factor_db:.1f} dB"], "Material is already dense; compression would reduce dynamics further."
    # Estimate how hard the limiter would work without compression.
    model = load_model or limiting.LimiterModel(x, sr, limiting.LimiterSettings(ceiling_dbtp=s.true_peak_ceiling))
    in_lufs = loudness.integrated_from_power(model.kpower, sr)
    # The model's ceiling may differ from this candidate's; shift the gain accordingly.
    ceiling_shift = model.settings.ceiling_dbtp - s.true_peak_ceiling
    est_gr = model.coarse_statistics(s.target_lufs - in_lufs + ceiling_shift)[1]
    meas["estimated_limiter_load_db"] = est_gr
    reasons = []
    if est_gr > 0.6 * max(s.max_limiter_gr, 0.5):
        reasons.append(f"Limiting alone would need about {est_gr:.1f} dB of peak reduction "
                       f"(allowed {s.max_limiter_gr:.1f} dB); compression shares the load.")
    if a.peak_to_loudness_ratio > 14.0 and s.target_lufs - a.integrated_lufs > 3.0:
        reasons.append(f"High peak-to-loudness ratio ({a.peak_to_loudness_ratio:.1f} dB) for the requested loudness.")
    if not reasons:
        return None, meas, [], "Dynamics already suit the target; limiter alone is sufficient."
    levels = compression.detector_levels(x, sr)
    active = levels[levels > levels.max() - 40]
    loud_level = float(np.percentile(active, 90)) if active.size else -20.0
    ratio = 1.3 + 1.2 * strength
    desired_gr = min(3.0, 0.5 + 2.5 * strength)
    threshold = loud_level - desired_gr / (1 - 1 / ratio)
    quiet_share = float(np.mean(active < threshold - 3.0)) if active.size else 1.0
    meas.update({"loud_passage_level_db": loud_level, "time_below_threshold_fraction": quiet_share})
    reasons.append(f"Threshold placed relative to loud passages; about {quiet_share * 100:.0f}% of the song "
                   "stays below it, preserving quieter passages.")
    cfg = compression.CompressorSettings(threshold_db=threshold, ratio=ratio, attack_ms=35.0 - 15.0 * strength,
                                         release_ms=250.0 - 100.0 * strength, knee_db=6.0,
                                         max_gr_db=2.0 + 4.0 * strength)
    return cfg, meas, reasons, ""


MULTIBAND_RELATIVE_SPREAD_DB = 6.0


def plan_multiband(x: np.ndarray, sr: int, strength: float):
    """Select individual bands whose dynamics deviate from the full-band signal."""
    hop = int(0.1 * sr)
    low = filters.apply_sos(filters.butter_lowpass(120.0, sr, 4), x)
    high = filters.apply_sos(filters.butter_highpass(5000.0, sr, 4), x)

    def level(sig):
        p = filters.frame_reduce(np.mean(sig ** 2, axis=1), hop, np.mean)
        return filters.power_db(p + 1e-20, -120.0) + 3.01

    full = level(x)
    low_l, high_l = level(low), level(high)
    act = full > full.max() - 30
    if act.sum() < 10:
        return [], {}

    def rel_spread(band):
        # spread of the band level relative to the full-band level, measured
        # only where the band itself carries meaningful energy
        mask = act & (band > band.max() - 30)
        if mask.sum() < 10:
            return 0.0, mask
        r = band[mask] - full[mask]
        return float(np.percentile(r, 95) - np.percentile(r, 50)), mask

    s_low, m_low = rel_spread(low_l)
    s_high, m_high = rel_spread(high_l)
    s_full = float(np.percentile(full[act], 95) - np.percentile(full[act], 50))
    meas = {"full_band_spread_db": s_full, "low_band_relative_spread_db": s_low,
            "high_band_relative_spread_db": s_high}
    plan: list = [None, None, None]
    reasons = []
    lo_l, hi_l = low_l[m_low], high_l[m_high]

    def cfg(levels):
        thr = float(np.percentile(levels, 90)) - 1.5
        return compression.CompressorSettings(threshold_db=thr, ratio=1.5 + strength, attack_ms=20.0,
                                              release_ms=180.0, knee_db=6.0, max_gr_db=1.5 + 1.5 * strength)

    limit = MULTIBAND_RELATIVE_SPREAD_DB
    if s_low > limit:
        plan[0] = cfg(lo_l)
        reasons.append(f"Low band rises {s_low:.1f} dB above its usual balance with the mix (limit {limit:.0f} dB).")
    if s_high > limit:
        plan[2] = cfg(hi_l)
        reasons.append(f"High band rises {s_high:.1f} dB above its usual balance with the mix (limit {limit:.0f} dB).")
    meas["reasons"] = reasons
    return plan, meas


def internal_checks(out: np.ndarray, source: np.ndarray, sr: int, after: AnalysisResult,
                    s: MasteringSettings) -> tuple[bool, list[dict]]:
    items = []

    def check(name, passed, message, value=None):
        items.append({"check": name, "passed": bool(passed), "message": message, "value": value})

    finite = bool(np.all(np.isfinite(out)))
    check("finite", finite, "All samples are finite." if finite else "Non-finite samples found.")
    check("duration", out.shape[0] == source.shape[0], "Duration matches the original.", out.shape[0] / sr)
    check("true_peak", after.true_peak_dbtp <= s.true_peak_ceiling + 0.05,
          f"True peak {after.true_peak_dbtp:.2f} dBTP vs ceiling {s.true_peak_ceiling:.2f} dBTP.", after.true_peak_dbtp)
    check("sample_peak", after.sample_peak_dbfs < 0.0, f"Sample peak {after.sample_peak_dbfs:.2f} dBFS.",
          after.sample_peak_dbfs)
    check("not_silent", after.integrated_lufs > -70, f"Integrated loudness {after.integrated_lufs:.1f} LUFS.",
          after.integrated_lufs)
    check("stereo", after.correlation > -0.2, f"Stereo correlation {after.correlation:+.2f}.", after.correlation)
    return all(i["passed"] for i in items), items


def intended_region_change(sr: int, tonal_curve, ref_curve, character: float) -> dict:
    """Expected change per region from the deliberate EQ decisions (dB)."""
    names = [n for n, _, _ in REGIONS]
    freqs = np.array([equalization.REGION_CENTRES[n] for n in names])
    total = np.zeros(len(freqs))
    for curve in (tonal_curve, ref_curve):
        if curve is not None and not curve.is_neutral:
            total += equalization.response_db(freqs, sr, curve, 0.0)
    if abs(character) > 1e-6:
        total += equalization.response_db(freqs, sr, None, character)
    # spectra are compared after normalisation, so remove the mean change
    total -= total.mean()
    return {n: float(v) for n, v in zip(names, total)}


def compute_metrics(before: AnalysisResult, after: AnalysisResult, lim: limiting.LimiterResult,
                    comp_gr: np.ndarray, psummary: dict, tonal_diff: dict, s: MasteringSettings,
                    reference: Optional[ReferenceTrack], intended: Optional[dict] = None) -> dict:
    active = comp_gr[comp_gr > 0.05]
    tonal_vals = [abs(v) for k, v in tonal_diff.items() if k != "Sub"]
    intended = intended or {}
    unintended = [abs(v - intended.get(k, 0.0)) for k, v in tonal_diff.items() if k != "Sub"]
    m = {
        "integrated_lufs": after.integrated_lufs,
        "target_lufs": s.target_lufs,
        "target_error_lu": after.integrated_lufs - s.target_lufs,
        "true_peak_dbtp": after.true_peak_dbtp,
        "ceiling_dbtp": s.true_peak_ceiling,
        "sample_peak_dbfs": after.sample_peak_dbfs,
        "loudness_range_lu": after.loudness_range_lu,
        "loudness_range_change_lu": after.loudness_range_lu - before.loudness_range_lu,
        "crest_factor_db": after.crest_factor_db,
        "crest_change_db": after.crest_factor_db - before.crest_factor_db,
        "plr_db": after.peak_to_loudness_ratio,
        "transient_change_db": psummary.get("transient_change_db", 0.0),
        "worst_passage_transient_change_db": psummary.get("worst_passage_transient_change_db", 0.0),
        "contrast_change_lu": psummary.get("contrast_change_lu", 0.0),
        "compressor_gr_max_db": float(comp_gr.max()) if comp_gr.size else 0.0,
        "compressor_gr_mean_db": float(active.mean()) if active.size else 0.0,
        "limiter_gr_peak_db": lim.gr_peak_db,
        "limiter_gr_p995_db": lim.gr_percentile_db,
        "limiter_gr_mean_db": lim.gr_mean_active_db,
        "tonal_max_change_db": max(tonal_vals) if tonal_vals else 0.0,
        "unintended_tonal_change_db": max(unintended) if unintended else 0.0,
        "low_band_change_db": tonal_diff.get("Bass", 0.0),
        "unintended_low_band_change_db": tonal_diff.get("Bass", 0.0) - intended.get("Bass", 0.0),
        "correlation": after.correlation,
        "correlation_change": after.correlation - before.correlation,
        "lf_correlation": after.lf_correlation,
        "lf_correlation_change": after.lf_correlation - before.lf_correlation,
        "target_reached": lim.target_reached,
    }
    if reference is not None:
        if reference.analysis is None:
            reference.analysis = analyze(reference.audio, reference.sample_rate)
        ref_regions = reference.analysis.region_levels_db
        names = [n for n, _, _ in REGIONS if n != "Sub"]
        m["reference_distance_before_db"] = float(np.mean([abs(before.region_levels_db[n] - ref_regions[n]) for n in names]))
        m["reference_distance_after_db"] = float(np.mean([abs(after.region_levels_db[n] - ref_regions[n]) for n in names]))
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in m.items()}


def master_once(source: np.ndarray, sr: int, settings: MasteringSettings, reference: Optional[ReferenceTrack] = None,
                progress: Optional[Progress] = None) -> tuple[AnalysisResult, MasterResult]:
    """Convenience: analyse and master in one call (used by scripts and tests)."""
    progress = progress or null_progress()
    a = analyze(source, sr, progress.sub(0.0, 0.2))
    return a, master(source, sr, settings, a, reference, progress=progress.sub(0.2, 1.0))


__all__ = ["MasteringSettings", "PROFILES", "SLIDER_RANGES", "settings_for_profile", "StageRecord", "MasterResult",
           "ReferenceTrack", "StageCache", "master", "master_once", "CHAIN_GROUPS", "spectral_profile"]
