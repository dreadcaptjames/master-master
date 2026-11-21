import numpy as np

from audio_mastering import testsignals
from audio_mastering.analysis import analyze
from audio_mastering.engine import (CHAIN_GROUPS, PROFILES, SLIDER_RANGES, MasteringSettings, StageCache, master,
                                    settings_for_profile)

SR = 44100


def test_master_does_not_modify_source(programme, programme_analysis):
    before = programme.copy()
    master(programme, SR, MasteringSettings(adaptive_revisions=False), programme_analysis)
    assert np.array_equal(programme, before)


def test_stage_records_complete(programme_master):
    keys = [s.key for s in programme_master.stages]
    for k in ("dc", "subsonic", "tonal_eq", "reference_eq", "character", "dynamic_eq", "multiband", "compressor",
              "lf_stereo", "enhancement", "limiter", "qc", "export"):
        assert k in keys
    groups = {g for g, _ in CHAIN_GROUPS}
    for s in programme_master.stages:
        assert s.group in groups
        assert s.status in {"applied", "bypassed", "partial", "flagged", "failed", "pending"}
        assert s.summary
    assert programme_master.stage("enhancement").status == "bypassed"      # never without permission
    assert programme_master.stage("character").status == "bypassed"        # neutral
    assert programme_master.stage("reference_eq").status == "bypassed"     # no reference


def test_output_respects_ceiling_and_target(programme_master):
    m = programme_master.metrics
    assert m["true_peak_dbtp"] <= -1.0 + 0.05
    assert m["sample_peak_dbfs"] < 0
    assert programme_master.audio.dtype == np.float32
    assert programme_master.audio.shape == (24 * SR, 2)
    assert len(programme_master.limiter_gr) > 0 and len(programme_master.compressor_gr) > 0


def test_well_mixed_material_gets_little_processing():
    from audio_mastering import loudness
    from audio_mastering.equalization import CurveEQ

    rng = np.random.default_rng(11)
    mid = testsignals.pink_noise(20, SR, seed=3, level_dbfs=-17)[:, 0]
    side = 0.25 * testsignals.pink_noise(20, SR, seed=4, level_dbfs=-17)[:, 0]
    x = np.stack([mid + side, mid - side], axis=1)
    # typical released-music tonal balance, with a natural roll-off below 30 Hz
    x = CurveEQ({20.0: -24.0, 40.0: 0.0, 160.0: 0.0, 1000.0: -8.0, 8000.0: -18.0}).apply(x, SR)
    from audio_mastering.filters import apply_sos, butter_highpass

    x = apply_sos(butter_highpass(30.0, SR, 4), stereo_lf_mono(x))
    x *= 10 ** ((-14 - loudness.integrated_loudness(x, SR)) / 20)
    a = analyze(x, SR)
    r = master(x, SR, MasteringSettings(target_lufs=-14.0, adaptive_revisions=False), a)
    applied = {s.key for s in r.stages if s.status in ("applied", "partial")}
    for key in ("dc", "subsonic", "dynamic_eq", "lf_stereo", "enhancement", "compressor"):
        assert key not in applied, key
    assert rng is not None


def stereo_lf_mono(x):
    from audio_mastering.stereo import stabilize_low_frequencies

    return stabilize_low_frequencies(x, SR, 150.0, 1.0)


def test_tonal_character_changes_output_and_neutral_matches_baseline(programme, programme_analysis):
    base = MasteringSettings(adaptive_revisions=False, multiband=False, dynamic_eq=False)
    r0 = master(programme, SR, base, programme_analysis)
    r0b = master(programme, SR, base.copy(), programme_analysis)
    assert np.array_equal(r0.audio, r0b.audio)                   # deterministic baseline
    bright = master(programme, SR, base.copy(tonal_character=100.0), programme_analysis)
    assert bright.stage("character").status == "applied"
    assert bright.tonal_difference["Brilliance"] > r0.tonal_difference["Brilliance"]


def test_stage_cache_reuse_is_identical(programme, programme_analysis):
    cache = StageCache()
    s = MasteringSettings(adaptive_revisions=False)
    a = master(programme, SR, s, programme_analysis, cache=cache)
    b = master(programme, SR, s, programme_analysis, cache=cache)
    assert np.array_equal(a.audio, b.audio)


def test_profiles_and_settings_roundtrip():
    assert set(PROFILES) == {"Dynamic", "Balanced", "Loud"}
    assert settings_for_profile("Dynamic").target_lufs == -15.0
    assert settings_for_profile("Balanced").target_lufs == -13.0
    assert settings_for_profile("Loud").target_lufs == -10.0
    s = MasteringSettings.from_dict({"target_lufs": -99, "tonal_character": 500, "unknown": 1})
    lo, hi = SLIDER_RANGES["target_lufs"][:2]
    assert s.target_lufs == lo and s.tonal_character == 100.0


def test_reference_eq_applied_with_reference(programme, programme_analysis):
    from audio_mastering.engine import ReferenceTrack
    from audio_mastering.filters import apply_sos, high_shelf

    ref = apply_sos(high_shelf(4000, 6.0, SR), programme.astype(np.float64))
    r = master(programme, SR, MasteringSettings(adaptive_revisions=False, reference_influence=100.0),
               programme_analysis, ReferenceTrack(ref, SR, "ref"))
    assert r.stage("reference_eq").status == "applied"
    assert r.stage("tonal_eq").status == "bypassed"
    assert "reference_distance_after_db" in r.metrics
