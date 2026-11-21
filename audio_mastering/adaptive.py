"""Adaptive mastering revisions.

After a render, the result is examined for specific technical problems. If
one is found, the relevant parameters are changed (never re-running the same
settings), the revision is rendered and compared, and it is accepted only
when the technical score improves without violating hard requirements.
Every attempt is recorded.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from . import candidates
from .engine import MasteringSettings, MasterResult, ReferenceTrack, StageCache, master
from .jobs import Progress, null_progress

MAX_REVISIONS = 3
MIN_IMPROVEMENT = 0.5  # score points

TRACKED = ["integrated_lufs", "true_peak_dbtp", "crest_change_db", "transient_change_db",
           "worst_passage_transient_change_db", "compressor_gr_mean_db", "limiter_gr_p995_db",
           "unintended_tonal_change_db", "lf_correlation"]


@dataclass
class Revision:
    problem: str
    parameter: str
    previous: float
    revised: float
    explanation: str
    changes: dict = field(default_factory=dict)


@dataclass
class RevisionRecord:
    attempt: int
    candidate: str
    problem: str
    parameter: str
    previous_value: float
    revised_value: float
    measurements_before: dict
    measurements_after: dict
    score_before: float
    score_after: float
    accepted: bool
    explanation: str

    def to_dict(self) -> dict:
        return asdict(self)


def diagnose(result: MasterResult, settings: MasteringSettings, user: MasteringSettings,
             tried: set[str]) -> Optional[Revision]:
    """Return the most important unresolved problem and a parameter change."""
    m = result.metrics
    comp_applied = (result.stage("compressor") is not None and result.stage("compressor").status == "applied")
    mb_applied = (result.stage("multiband") is not None and result.stage("multiband").status == "applied")

    def option(code, condition, parameter, new_value, problem, explanation, **extra):
        if code in tried or not condition:
            return None
        old = getattr(settings, parameter)
        if abs(float(new_value) - float(old)) < 1e-6:
            return None
        changes = {parameter: new_value} | extra
        return Revision(problem, parameter, float(old), float(new_value), explanation, changes) , code

    checks = [
        option("true_peak", m["true_peak_dbtp"] > user.true_peak_ceiling + 0.05, "ceiling_margin_db",
               settings.ceiling_margin_db + 0.3, "Output validation: true peak above ceiling",
               "Tighten the internal limiter ceiling by 0.3 dB."),
        option("transient_comp", m["worst_passage_transient_change_db"] < -3.0 and comp_applied,
               "compression_strength", round(settings.compression_strength * 0.6, 1),
               f"Localised transient loss ({m['worst_passage_transient_change_db']:.1f} dB)",
               "Reduce compression strength by 40% to let transients through."),
        option("limiter_load", m["limiter_gr_p995_db"] > 0.9 * max(user.max_limiter_gr, 0.5)
               and (m["worst_passage_transient_change_db"] < -2.0 or m["crest_change_db"] < -5.0),
               "target_lufs", round(settings.target_lufs - 1.0, 2),
               f"Heavy limiting ({m['limiter_gr_p995_db']:.1f} dB) with dynamic loss",
               "Lower the target loudness by 1 LU so the limiter works less."),
        option("compression", m["compressor_gr_mean_db"] > 3.0, "compression_strength",
               round(settings.compression_strength * 0.6, 1),
               f"Excessive compression ({m['compressor_gr_mean_db']:.1f} dB mean)",
               "Reduce compression strength by 40%."),
        option("transient_target", m["worst_passage_transient_change_db"] < -3.0, "target_lufs",
               round(settings.target_lufs - 1.0, 2),
               f"Localised transient loss ({m['worst_passage_transient_change_db']:.1f} dB)",
               "Lower the target loudness by 1 LU."),
        option("reference", "reference_distance_after_db" in m
               and m.get("reference_distance_after_db", 0) > m.get("reference_distance_before_db", 0) + 0.2,
               "reference_influence", round(settings.reference_influence * 0.5, 1),
               "Reference tonal mismatch increased", "Halve the reference-EQ influence."),
        option("tonal_dynamics", m["unintended_tonal_change_db"] > 2.0 and (mb_applied or comp_applied),
               "compression_strength", round(settings.compression_strength * 0.6, 1),
               f"Unintended tonal change ({m['unintended_tonal_change_db']:.1f} dB) from dynamics processing",
               "Reduce compression strength (broadband and multiband) by 40%."),
        option("tonal_eq", m["tonal_max_change_db"] > 2.5 and result.stage("tonal_eq").status == "applied",
               "tonal_correction_scale", round(settings.tonal_correction_scale * 0.5, 3),
               f"Large tonal deviation ({m['tonal_max_change_db']:.1f} dB)", "Halve the tonal EQ correction."),
        option("low_end", abs(m["unintended_low_band_change_db"]) > 1.5, "max_limiter_gr",
               round(max(0.5, settings.max_limiter_gr * 0.75), 2),
               f"Low-frequency balance changed by {m['unintended_low_band_change_db']:+.1f} dB",
               "Reduce permitted limiter gain reduction by 25% (limiting affects bass-heavy passages most)."),
        option("stereo", m["lf_correlation"] < 0.5 and not settings.lf_stereo, "lf_stereo", 1.0,
               f"Poor low-frequency stereo compatibility ({m['lf_correlation']:+.2f})",
               "Enable low-frequency stereo stabilization."),
    ]
    for item in checks:
        if item is not None:
            revision, code = item
            revision.changes["_code"] = code
            return revision
    return None


def master_adaptive(source, sr: int, settings: MasteringSettings, analysis, reference: Optional[ReferenceTrack],
                    label: str, user: MasteringSettings, progress: Optional[Progress] = None,
                    cache: Optional[StageCache] = None, passages=None,
                    max_revisions: int = MAX_REVISIONS) -> MasterResult:
    """Render once and, if enabled, attempt bounded parameter revisions."""
    progress = progress or null_progress()
    enabled = settings.adaptive_revisions
    share = 1.0 / (1 + (max_revisions if enabled else 0))
    current = master(source, sr, settings, analysis, reference, label, progress.sub(0.0, share), cache, passages)
    current.score = candidates.score(current, user)
    if not enabled:
        return current
    records: list[RevisionRecord] = []
    tried: set[str] = set()
    current_settings = settings
    for attempt in range(1, max_revisions + 1):
        progress.check()
        rev = diagnose(current, current_settings, user, tried)
        if rev is None:
            break
        code = rev.changes.pop("_code")
        tried.add(code)
        new_settings = current_settings.copy(**rev.changes)
        sub = progress.sub(share * attempt, share * (attempt + 1))
        sub.update(0.0, f"Revision {attempt}: {rev.problem}")
        candidate = master(source, sr, new_settings, analysis, reference, label, sub, cache, passages)
        candidate.score = candidates.score(candidate, user)
        before_s, after_s = current.score["total"], candidate.score["total"]
        ok = candidate.score["eligible"] and (after_s >= before_s + MIN_IMPROVEMENT or
                                               (not current.score["eligible"] and candidate.score["eligible"]))
        if ok:
            why = f"Accepted: technical score {before_s:.1f} -> {after_s:.1f} with all hard requirements met."
        elif not candidate.score["eligible"]:
            why = "Rejected: revision violates hard requirements (" + "; ".join(candidate.score["hard_failures"]) + ")."
        else:
            why = f"Rejected: technical score {before_s:.1f} -> {after_s:.1f} did not improve enough (needs +{MIN_IMPROVEMENT})."
        records.append(RevisionRecord(
            attempt=attempt, candidate=label, problem=rev.problem, parameter=rev.parameter,
            previous_value=rev.previous, revised_value=rev.revised,
            measurements_before={k: current.metrics.get(k) for k in TRACKED},
            measurements_after={k: candidate.metrics.get(k) for k in TRACKED},
            score_before=before_s, score_after=after_s, accepted=ok,
            explanation=f"{rev.explanation} {why}"))
        if ok:
            current, current_settings = candidate, new_settings
    current.revisions = records
    progress.update(1.0, "Adaptive evaluation complete")
    return current
