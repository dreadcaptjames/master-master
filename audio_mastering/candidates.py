"""Three independently rendered mastering candidates with transparent scoring.

Scores are technical indicators computed from defined measurements. They
are **not** a measure of perceived audio quality; the user decides which
candidate becomes the final master after listening.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from .engine import MasteringSettings, MasterResult

# Weights of each score component (sum to 1). Documented in docs/MEASUREMENTS.md.
WEIGHTS = {
    "loudness": 0.18,
    "transients": 0.16,
    "dynamics": 0.12,
    "loudness_range": 0.08,
    "limiter": 0.12,
    "compression": 0.08,
    "tonal": 0.12,
    "stereo": 0.08,
    "reference": 0.06,
}


@dataclass
class CandidateDefinition:
    key: str
    name: str
    objective: str
    derive: Callable[[MasteringSettings], MasteringSettings]


def _dynamic(s: MasteringSettings) -> MasteringSettings:
    return s.copy(target_lufs=max(-20.0, s.target_lufs - 2.0), compression_strength=s.compression_strength * 0.6,
                  max_limiter_gr=max(1.0, s.max_limiter_gr * 0.6))


def _balanced(s: MasteringSettings) -> MasteringSettings:
    return s.copy()


def _dense(s: MasteringSettings) -> MasteringSettings:
    return s.copy(target_lufs=min(-6.0, s.target_lufs + 2.0),
                  compression_strength=min(100.0, s.compression_strength * 1.3 + 10.0),
                  max_limiter_gr=min(10.0, s.max_limiter_gr * 1.5))


CANDIDATES = [
    CandidateDefinition("A", "Dynamic", "Preserve dynamics and transient impact.", _dynamic),
    CandidateDefinition("B", "Balanced", "Compromise between dynamics, tonal clarity and loudness.", _balanced),
    CandidateDefinition("C", "Dense", "Greater loudness and density within safety constraints.", _dense),
]


def _clip(v: float) -> float:
    return float(min(100.0, max(0.0, v)))


def hard_requirements(result: MasterResult, user: MasteringSettings) -> list[str]:
    """Return violated hard safety requirements (empty when all pass)."""
    m = result.metrics
    failures = []
    if m["true_peak_dbtp"] > user.true_peak_ceiling + 0.05:
        failures.append(f"True peak {m['true_peak_dbtp']:.2f} dBTP exceeds ceiling {user.true_peak_ceiling:.2f} dBTP")
    if m["sample_peak_dbfs"] >= 0.0:
        failures.append("Sample peak reaches full scale")
    qc = result.stage("qc")
    if qc is not None and qc.status == "failed":
        failures.append("Internal verification failed")
    if not np.all(np.isfinite(result.audio[:: max(1, len(result.audio) // 100000)])):
        failures.append("Non-finite samples")
    return failures


def score(result: MasterResult, user: MasteringSettings) -> dict:
    """Technical score (0-100) per component and weighted total."""
    m = result.metrics
    comps = {
        "loudness": _clip(100 - 25 * abs(m["integrated_lufs"] - user.target_lufs)),
        "transients": _clip(100 + 15 * min(0.0, m["transient_change_db"]) + 8 * min(0.0, m["worst_passage_transient_change_db"] + 1.0)),
        "dynamics": _clip(100 + 8 * min(0.0, m["crest_change_db"] + 1.0)),
        "loudness_range": _clip(100 + 12 * min(0.0, m["loudness_range_change_lu"] + 0.5)),
        "limiter": _clip(100 - 12 * max(0.0, m["limiter_gr_p995_db"] - 1.0) - 3 * max(0.0, m["limiter_gr_peak_db"] - 3.0)),
        "compression": _clip(100 - 15 * max(0.0, m["compressor_gr_mean_db"] - 0.5)),
        "tonal": _clip(100 - 20 * max(0.0, m.get("unintended_tonal_change_db", 0.0) - 0.5)),
        "stereo": _clip(100 - 200 * max(0.0, -m["correlation_change"] - 0.02) - 200 * max(0.0, -m["lf_correlation_change"] - 0.02)),
    }
    weights = dict(WEIGHTS)
    if "reference_distance_after_db" in m:
        comps["reference"] = _clip(100 - 25 * m["reference_distance_after_db"])
    else:
        weights.pop("reference")
    total_w = sum(weights.values())
    total = sum(comps[k] * w for k, w in weights.items()) / total_w
    failures = hard_requirements(result, user)
    return {
        "components": {k: round(v, 1) for k, v in comps.items()},
        "weights": {k: round(w / total_w, 3) for k, w in weights.items()},
        "total": round(total, 1),
        "hard_failures": failures,
        "eligible": not failures,
        "disclaimer": "Technical indicator only; not a measure of perceived audio quality.",
    }


def recommend(results: list[MasterResult], user: MasteringSettings) -> dict:
    """Pick the highest technical score among eligible candidates and explain tradeoffs."""
    scored = [(r, score(r, user)) for r in results]
    eligible = [(r, s) for r, s in scored if s["eligible"]]
    if not eligible:
        return {"recommended": None, "explanation": "No candidate met the hard safety requirements.", "tradeoffs": []}
    best, best_s = max(eligible, key=lambda rs: rs[1]["total"])
    tradeoffs = []
    for r, s in scored:
        if r is best:
            continue
        m, bm = r.metrics, best.metrics
        parts = [f"{r.label}: score {s['total']:.1f}"]
        parts.append(f"{m['integrated_lufs'] - bm['integrated_lufs']:+.1f} LU loudness")
        parts.append(f"{m['transient_change_db'] - bm['transient_change_db']:+.1f} dB transient strength")
        parts.append(f"{m['crest_change_db'] - bm['crest_change_db']:+.1f} dB crest factor")
        parts.append(f"{m['limiter_gr_p995_db'] - bm['limiter_gr_p995_db']:+.1f} dB limiter reduction")
        if not s["eligible"]:
            parts.append("not eligible: " + "; ".join(s["hard_failures"]))
        tradeoffs.append(", ".join(parts) + f" (relative to {best.label})")
    strongest = max(best_s["components"].items(), key=lambda kv: kv[1])[0]
    weakest = min(best_s["components"].items(), key=lambda kv: kv[1])[0]
    explanation = (f"{best.label} has the highest technical score ({best_s['total']:.1f}). "
                   f"Its strongest measured area is {strongest.replace('_', ' ')} and its weakest is "
                   f"{weakest.replace('_', ' ')}. Listen to all candidates at matched loudness before approving.")
    return {"recommended": best.label, "explanation": explanation, "tradeoffs": tradeoffs}


def comparison_table(results: list[MasterResult]) -> list[dict]:
    """Rows of the numerical candidate comparison."""
    keys = [
        ("Integrated loudness", "integrated_lufs", "LUFS"),
        ("True peak", "true_peak_dbtp", "dBTP"),
        ("Loudness range", "loudness_range_lu", "LU"),
        ("Crest factor", "crest_factor_db", "dB"),
        ("Transient change", "transient_change_db", "dB"),
        ("Worst passage transient change", "worst_passage_transient_change_db", "dB"),
        ("Compressor GR (mean active)", "compressor_gr_mean_db", "dB"),
        ("Limiter GR (99.5th pct)", "limiter_gr_p995_db", "dB"),
        ("Limiter GR (peak)", "limiter_gr_peak_db", "dB"),
        ("Unintended tonal change", "unintended_tonal_change_db", "dB"),
        ("Stereo correlation", "correlation", ""),
        ("LF correlation", "lf_correlation", ""),
    ]
    rows = []
    for label, key, unit in keys:
        rows.append({"metric": label, "unit": unit, "values": {r.label: r.metrics.get(key) for r in results}})
    rows.append({"metric": "Internal validation", "unit": "",
                 "values": {r.label: ("pass" if (r.score or {}).get("eligible", True) else "fail") for r in results}})
    rows.append({"metric": "Technical score", "unit": "/100",
                 "values": {r.label: (r.score or {}).get("total") for r in results}})
    return rows


def candidate_label(defn: CandidateDefinition) -> str:
    return f"{defn.key}: {defn.name}"


def find_definition(label: str) -> Optional[CandidateDefinition]:
    return next((d for d in CANDIDATES if candidate_label(d) == label), None)
