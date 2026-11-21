"""EQ, compression, limiting, stereo and enhancement behaviour."""

import numpy as np
import pytest

from audio_mastering import compression, equalization, filters, limiting, stereo, testsignals
from audio_mastering.enhancement import harmonic_enhance

SR = 48000


# ----------------------------------------------------------------------------- EQ

def test_tonal_character_neutral_is_true_bypass():
    x = testsignals.pink_noise(2, SR)
    assert equalization.tonal_character_sos(0.0, SR) is None
    assert equalization.apply_tonal_character(x, SR, 0.0) is x


@pytest.mark.parametrize("amount", [1.0, -1.0, 0.5, -0.3])
def test_tonal_character_bounds(amount):
    sos = equalization.tonal_character_sos(amount, SR)
    freqs = np.array([30.0, 60.0, 1000.0, 12000.0, 16000.0])
    resp = filters.sos_response_db(sos, freqs, SR)
    assert np.all(np.abs(resp[[0, 1]]) <= 0.5 + 0.05)       # low frequencies within 0.5 dB
    assert np.all(np.abs(resp[[3, 4]]) <= 1.5 + 0.05)       # high frequencies within 1.5 dB
    assert abs(resp[2]) < 0.4
    if amount > 0:
        assert resp[4] > 0 and resp[0] < 0
    else:
        assert resp[4] < 0 and resp[0] > 0


def test_tonal_character_changes_audio():
    x = testsignals.pink_noise(2, SR)
    y = equalization.apply_tonal_character(x, SR, 1.0)
    assert not np.allclose(x, y)


def test_curve_eq_matches_control_points():
    curve = equalization.CurveEQ({100.0: 2.0, 1000.0: 0.0, 8000.0: -2.0})
    h = curve.design(SR)
    resp = filters.fir_response_db(h, np.array([100.0, 1000.0, 8000.0]), SR)
    assert np.allclose(resp, [2.0, 0.0, -2.0], atol=0.3)
    assert equalization.CurveEQ({100.0: 0.0}).is_neutral


def test_tonal_correction_is_bounded_and_selective():
    dev = {"Sub": 9.0, "Bass": 6.0, "Low-mid": 1.0, "Mid": 0.0, "Upper-mid": -0.5, "Presence": -7.0, "Brilliance": 2.0}
    curve, reasons = equalization.plan_tonal_correction(dev)
    gains = {name: curve.points[equalization.REGION_CENTRES[name]] for name in dev if name != "Sub"}
    assert all(abs(g) <= equalization.TONAL_MAX_CORRECTION_DB + 1e-9 for g in gains.values())
    assert gains["Bass"] < 0 and gains["Presence"] > 0
    assert gains["Low-mid"] == 0.0 and gains["Mid"] == 0.0 and gains["Brilliance"] == 0.0
    assert "Bass" in reasons and "Mid" not in reasons


def test_reference_match_moves_toward_reference_and_is_bounded():
    from audio_mastering.analysis import spectral_profile

    src = testsignals.pink_noise(8, SR, seed=1)
    ref = filters.apply_sos(filters.high_shelf(5000, 8.0, SR), testsignals.pink_noise(8, SR, seed=2))
    curve, info = equalization.plan_reference_match(src, ref, SR, SR, influence=1.0)
    assert curve.max_abs_gain() <= equalization.REFERENCE_MAX_CORRECTION_DB * 2 + 1e-6
    y = curve.apply(src, SR)
    before = spectral_profile(src, SR)["regions"]
    after = spectral_profile(y, SR)["regions"]
    target = spectral_profile(ref, SR)["regions"]
    dist_before = abs(before["Brilliance"] - target["Brilliance"])
    dist_after = abs(after["Brilliance"] - target["Brilliance"])
    assert dist_after < dist_before
    half, _ = equalization.plan_reference_match(src, ref, SR, SR, influence=0.5)
    assert half.max_abs_gain() < curve.max_abs_gain()
    zero, _ = equalization.plan_reference_match(src, ref, SR, SR, influence=0.0)
    assert zero.is_neutral


def test_dynamic_eq_acts_only_during_bursts():
    from scipy import signal

    base = testsignals.pink_noise(6, SR, level_dbfs=-24)
    rng = np.random.default_rng(0)
    burst = signal.sosfilt(signal.butter(4, [2700, 3700], btype="bandpass", fs=SR, output="sos"),
                           rng.standard_normal((len(base), 2)), axis=0)
    env = np.zeros(len(base))
    env[2 * SR:int(2.5 * SR)] = 1.0
    x = base + 0.7 * burst * env[:, None]
    band = equalization.DynamicBand(3150.0, 2.0, 6.0, 3.0, 4.0)
    y, grs, hop = equalization.dynamic_eq(x, SR, [band])
    gr = grs[0]
    burst_gr = gr[int(2.1 / hop):int(2.4 / hop)].max()
    calm_gr = np.percentile(gr[: int(1.5 / hop)], 95)
    assert burst_gr > 1.0
    assert calm_gr < 0.3
    assert burst_gr <= band.max_cut_db + 1e-6


# ----------------------------------------------------------------------------- compression

def test_static_curve():
    gr = compression.static_curve(np.array([-40.0, -20.0, -10.0, 0.0]), -20.0, 2.0, 0.0)
    assert np.allclose(gr, [0, 0, 5, 10])


def test_compressor_reduces_loud_and_leaves_quiet():
    quiet = testsignals.pink_noise(3, SR, level_dbfs=-40)
    loud = testsignals.pink_noise(3, SR, level_dbfs=-10)
    cfg = compression.CompressorSettings(threshold_db=-20, ratio=3.0, attack_ms=10, release_ms=100, max_gr_db=12)
    yq, grq = compression.compress(quiet, SR, cfg)
    yl, grl = compression.compress(loud, SR, cfg)
    assert grq.max() < 0.1 and np.allclose(yq, quiet)
    assert grl[50:].mean() > 3.0


def test_compressor_attack_preserves_transient_onset():
    x = np.zeros((SR, 2))
    x[SR // 2:, :] = 0.8 * np.sin(2 * np.pi * 200 * np.arange(SR // 2) / SR)[:, None]
    cfg = compression.CompressorSettings(threshold_db=-30, ratio=4.0, attack_ms=30, release_ms=200, max_gr_db=20)
    y, gr = compression.compress(x, SR, cfg)
    onset = slice(SR // 2, SR // 2 + int(0.002 * SR))
    later = slice(SR // 2 + int(0.2 * SR), SR // 2 + int(0.25 * SR))
    assert np.abs(y[onset]).max() > 0.6 * np.abs(x[onset]).max()   # first 2 ms mostly untouched
    assert np.abs(y[later]).max() < 0.5 * np.abs(x[later]).max()   # settled gain reduction


def test_multiband_bypass_reconstructs_exactly():
    x = testsignals.pink_noise(2, SR)
    y, _ = compression.multiband_compress(x, SR, [120.0, 5000.0], [None, None, None])
    assert np.max(np.abs(y - x)) < 1e-9


# ----------------------------------------------------------------------------- limiting

def test_limiter_respects_true_peak_ceiling(programme):
    res = limiting.limit_to_target(programme, 44100, -11.0, 10.0, limiting.LimiterSettings(ceiling_dbtp=-1.0))
    tp = filters.db(filters.true_peak_envelope(res.audio).max())
    assert tp <= -1.0 + 1e-3
    assert res.achieved_true_peak <= -1.0


def test_limiter_reaches_feasible_target(programme):
    res = limiting.limit_to_target(programme, 44100, -16.0, 6.0)
    assert res.target_reached and abs(res.achieved_lufs - (-16.0)) < 0.3


def test_limiter_misses_target_instead_of_over_limiting(programme):
    res = limiting.limit_to_target(programme, 44100, -7.0, 2.0)
    assert not res.target_reached
    assert res.constrained_by == "max_gain_reduction"
    assert res.gr_percentile_db <= 2.0 + 0.3
    assert res.achieved_lufs < -8.0
    assert res.notes


def test_limiter_gain_curve_never_below_requirement(programme):
    model = limiting.LimiterModel(programme, 44100, limiting.LimiterSettings())
    gr = model.gain_reduction(10.0)
    need = np.maximum(0.0, filters.db(filters.true_peak_envelope(programme)) + 10.0 - model.internal_ceiling)
    assert np.all(gr >= need - 1e-6)


# ----------------------------------------------------------------------------- stereo / enhancement

def test_lf_stabilization_reduces_low_side_only():
    rng = np.random.default_rng(5)
    left = testsignals.pink_noise(4, SR, seed=1)[:, 0]
    right = testsignals.pink_noise(4, SR, seed=2)[:, 0]
    x = np.stack([left, right], axis=1)
    y = stereo.stabilize_low_frequencies(x, SR, 100.0, 1.0)
    lp = filters.butter_lowpass(60.0, SR, 4)
    hp = filters.butter_highpass(1000.0, SR, 4)
    side_lf_before = np.std(filters.apply_sos(lp, (x[:, 0] - x[:, 1])))
    side_lf_after = np.std(filters.apply_sos(lp, (y[:, 0] - y[:, 1])))
    side_hf_before = np.std(filters.apply_sos(hp, (x[:, 0] - x[:, 1])))
    side_hf_after = np.std(filters.apply_sos(hp, (y[:, 0] - y[:, 1])))
    assert side_lf_after < 0.3 * side_lf_before
    assert abs(side_hf_after / side_hf_before - 1) < 0.02
    mid_before = x[:, 0] + x[:, 1]
    assert np.allclose(y[:, 0] + y[:, 1], mid_before, atol=1e-9)
    assert rng is not None


def test_enhancement_disabled_and_subtle():
    x = testsignals.sine(1000.0, 1.0, SR, 0.5)
    assert harmonic_enhance(x, SR, 0.0) is not None
    assert np.allclose(harmonic_enhance(x, SR, 0.0), x)
    y = harmonic_enhance(x, SR, 0.5)
    spec = np.abs(np.fft.rfft(y[:, 0] * np.hanning(len(y))))
    f = np.fft.rfftfreq(len(y), 1 / SR)
    fund = spec[np.argmin(np.abs(f - 1000))]
    third = spec[np.argmin(np.abs(f - 3000))]
    ratio_db = 20 * np.log10(third / fund)
    assert -60 < ratio_db < -20     # harmonics added, but well below the programme
