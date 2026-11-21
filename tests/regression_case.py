"""Established regression recordings and the default mastering metrics they produce."""

from __future__ import annotations

import hashlib
import platform

import numpy as np

from audio_mastering import testsignals
from audio_mastering.analysis import analyze
from audio_mastering.engine import MasteringSettings, master

SR = 44100
KEYS = ["integrated_lufs", "true_peak_dbtp", "sample_peak_dbfs", "loudness_range_lu", "crest_factor_db",
        "limiter_gr_p995_db", "limiter_gr_peak_db", "compressor_gr_mean_db", "transient_change_db"]


def cases():
    yield "programme_default", testsignals.generate_programme(SR, 6.0, seed=1234), MasteringSettings(
        adaptive_revisions=False, generate_candidates=False)
    yield "programme_loud", testsignals.generate_programme(SR, 4.0, seed=77), MasteringSettings(
        profile="Loud", target_lufs=-10.0, max_limiter_gr=7.0, compression_strength=70.0, adaptive_revisions=False)


def render_case() -> dict:
    out = {"platform": f"{platform.system()}-{platform.machine()}", "cases": {}}
    for name, audio, settings in cases():
        r = master(audio, SR, settings, analyze(audio, SR))
        q = np.round(r.audio.astype(np.float64) * 2 ** 20).astype(np.int64)
        out["cases"][name] = {
            "metrics": {k: round(float(r.metrics[k]), 4) for k in KEYS},
            "stages": {s.key: s.status for s in r.stages},
            "sha256_q20": hashlib.sha256(q.tobytes()).hexdigest(),
        }
    return out
