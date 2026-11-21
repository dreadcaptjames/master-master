import numpy as np

from audio_mastering.audition import CROSSFADE_SECONDS, AudioEngine, OutputDevice, choose_device
from audio_mastering.spectrum import SpectrumAnalyzer

SR = 48000


def _engine():
    t = np.arange(SR * 4) / SR
    orig = np.stack([0.1 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1).astype(np.float32)
    mast = (orig * 4).astype(np.float32)   # +12 dB louder "master"
    e = AudioEngine()
    e.set_sources({"Original": orig, "Master": mast}, SR, {"Original": -26.0, "Master": -14.0})
    return e, orig, mast


def test_shared_timeline_and_switch_keeps_position():
    e, orig, mast = _engine()
    e.loudness_matched = False
    e.select("Original")
    e.play()
    e.render(SR)                      # 1 s
    pos = e.position
    e.select("Master")
    e.render(1024)
    assert e.position == pos + 1024
    assert e.active == "Master"
    e.seek(2.5)
    assert abs(e.position_seconds - 2.5) < 1e-6


def test_crossfade_has_no_click_and_correct_length():
    e, orig, mast = _engine()
    e.loudness_matched = False
    e.select("Original")
    e.play()
    e.render(SR)
    e.select("Master")
    block = e.render(int(CROSSFADE_SECONDS * SR) + 512)
    start = SR
    expected_start = orig[start, 0]
    assert abs(block[0, 0] - expected_start) < 1e-3            # begins on the old source
    n = int(CROSSFADE_SECONDS * SR)
    assert np.allclose(block[n + 10:, 0], mast[start + n + 10:start + len(block), 0], atol=1e-6)  # ends on the new one
    assert np.max(np.abs(np.diff(block[:, 0]))) < 0.05          # smooth (no step discontinuity)


def test_loudness_matching_is_attenuation_only():
    e, orig, mast = _engine()
    e.loudness_matched = True
    assert e.gain_db("Original") == 0.0
    assert abs(e.gain_db("Master") - (-12.0)) < 1e-9
    e.loudness_matched = False
    assert e.gain_db("Master") == 0.0


def test_stop_pause_and_end_of_track():
    e, orig, mast = _engine()
    e.select("Original")
    e.play()
    e.render(1000)
    e.pause()
    assert not e.render(256).any()
    e.stop()
    assert e.position == 0
    e.seek(3.99)
    e.play()
    e.render(SR)
    assert not e.playing and e.position == e.length


def test_device_selection_logic():
    devs = [OutputDevice("System default output", None, True), OutputDevice("USB Interface", 1),
            OutputDevice("HDMI", 2)]
    assert choose_device(devs, "USB Interface").name == "USB Interface"
    assert choose_device(devs, "Missing device").is_default
    assert choose_device(devs, "").is_default
    assert choose_device([], "x") is None


def test_spectrum_bands_follow_signal():
    an = SpectrumAnalyzer(SR, n_bands=40)
    assert len(an.centres) == 40
    t = np.arange(4096) / SR
    levels = an.analyze(0.5 * np.sin(2 * np.pi * 1000 * t))
    peak_band = int(np.argmax(levels))
    assert an.edges[peak_band] <= 1000 <= an.edges[peak_band + 1]
    assert levels[peak_band] > -12
    lv, pk = an.update(0.5 * np.sin(2 * np.pi * 1000 * t), 0.033, 1.0)
    for _ in range(60):
        lv, pk2 = an.update(np.zeros(4096), 0.033, 1.0)
    assert pk2[peak_band] < pk[peak_band]                     # peak hold eventually decays
