import numpy as np
import pyloudnorm as pyln

from audio_mastering import loudness, testsignals
from audio_mastering.analysis import analyze
from audio_mastering.filters import db, true_peak_envelope

SR = 48000


def test_integrated_matches_pyloudnorm_on_noise():
    x = testsignals.pink_noise(10.0, SR, level_dbfs=-20.0)
    ours = loudness.integrated_loudness(x, SR)
    ref = pyln.Meter(SR).integrated_loudness(x)
    assert abs(ours - ref) < 0.1


def test_integrated_matches_pyloudnorm_on_programme(programme):
    ours = loudness.integrated_loudness(programme, 44100)
    ref = pyln.Meter(44100).integrated_loudness(programme.astype(np.float64))
    assert abs(ours - ref) < 0.2


def test_reference_sine_level():
    # A 997 Hz sine at -20 dBFS in both channels reads about -20 LUFS (+3 dB for two channels, -3 dB sine RMS).
    x = testsignals.sine(997.0, 10.0, SR, amplitude=10 ** (-20 / 20))
    assert abs(loudness.integrated_loudness(x, SR) - (-20.0)) < 0.25


def test_silence_and_gating():
    assert loudness.integrated_loudness(np.zeros((SR * 5, 2)), SR) <= -70
    loud = testsignals.pink_noise(5.0, SR, level_dbfs=-20)
    quiet = testsignals.pink_noise(5.0, SR, level_dbfs=-60)
    gated = loudness.integrated_loudness(np.concatenate([loud, quiet]), SR)
    assert abs(gated - loudness.integrated_loudness(loud, SR)) < 0.5  # relative gate removes the quiet half


def test_loudness_range_steady_vs_dynamic():
    steady = testsignals.pink_noise(30.0, SR, level_dbfs=-20)
    p = loudness.kweighted_power(steady, SR)
    st, _ = loudness.short_term_series(p, SR)
    assert loudness.loudness_range(st) < 1.0
    dyn = np.concatenate([testsignals.pink_noise(15, SR, level_dbfs=-30), testsignals.pink_noise(15, SR, level_dbfs=-15)])
    st2, _ = loudness.short_term_series(loudness.kweighted_power(dyn, SR), SR)
    assert 10 < loudness.loudness_range(st2) < 17


def test_true_peak_detects_intersample_overs():
    n = SR
    t = np.arange(n)
    x = np.sin(2 * np.pi * (SR / 4) * t / SR + np.pi / 4)  # samples at +-0.707, true peak 1.0
    x = np.stack([x, x], axis=1)
    sample_peak = db(np.abs(x).max())
    tp = db(true_peak_envelope(x).max())
    assert abs(sample_peak - (-3.01)) < 0.05
    assert tp > -0.3


def test_analysis_true_peak_not_below_sample_peak(programme_analysis):
    assert programme_analysis.true_peak_dbtp >= programme_analysis.sample_peak_dbfs - 1e-6
