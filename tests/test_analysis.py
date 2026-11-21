import numpy as np

from audio_mastering import testsignals
from audio_mastering.analysis import analyze

SR = 44100


def test_whole_song_analysis_fields(programme_analysis):
    a = programme_analysis
    assert abs(a.duration - 24.0) < 1e-6
    assert -30 < a.integrated_lufs < -10
    assert a.loudness_range_lu > 5
    assert a.crest_factor_db > 10
    assert 0 < a.correlation <= 1
    assert a.transient_count > 10
    # series cover the whole recording, not just the first seconds
    assert len(a.series.short_term_lufs) * a.series.hop >= 23.5
    # quiet first section is clearly quieter than later sections in the measured series
    q = a.series.momentary_lufs[10:50].mean()
    loud = a.series.momentary_lufs[80:110].mean()
    assert loud - q > 8
    assert set(a.region_levels_db) == {"Sub", "Bass", "Low-mid", "Mid", "Upper-mid", "Presence", "Brilliance"}
    assert a.summary()["integrated_lufs"] == round(a.integrated_lufs, 4)


def test_dc_offset_detected():
    x = testsignals.pink_noise(5, SR, level_dbfs=-20) + 0.02
    a = analyze(x, SR)
    assert a.dc_offset_dbfs > -40
    assert any(f["code"] == "dc_offset" for f in a.flags)


def test_clipping_detected():
    x = np.clip(testsignals.pink_noise(5, SR, level_dbfs=-6) * 3, -1.0, 1.0)
    a = analyze(x, SR)
    assert a.clipping_suspected
    assert any(f["code"] == "clipping" for f in a.flags)


def test_phase_inversion_and_lf_correlation():
    x = testsignals.pink_noise(5, SR, level_dbfs=-20)
    x[:, 1] = -x[:, 0]
    a = analyze(x, SR)
    assert a.correlation < -0.9
    assert a.lf_correlation < -0.9
    assert any(f["code"] == "phase" for f in a.flags)


def test_silence_and_abrupt_boundaries():
    noise = testsignals.pink_noise(4, SR, level_dbfs=-20)
    gap = np.zeros((int(1.5 * SR), 2))
    x = np.concatenate([np.zeros((SR, 2)), noise, gap, noise])
    a = analyze(x, SR)
    assert a.leading_silence_s >= 0.9
    assert a.internal_silences
    assert a.abrupt_end and not a.abrupt_start


def test_intermittent_excess_found_at_burst_frequency():
    from scipy import signal

    base = testsignals.pink_noise(20, SR, level_dbfs=-24)
    rng = np.random.default_rng(3)
    burst = signal.sosfilt(signal.butter(4, [2800, 3600], btype="bandpass", fs=SR, output="sos"),
                           rng.standard_normal((len(base), 2)), axis=0)
    env = np.zeros(len(base))
    for start in range(0, len(base), 2 * SR):
        env[start:start + int(0.25 * SR)] = 1.0
    x = base + 0.6 * burst * env[:, None]
    a = analyze(x, SR)
    freqs = [e["frequency_hz"] for e in a.intermittent_excess]
    assert any(2400 <= f <= 4100 for f in freqs), freqs
