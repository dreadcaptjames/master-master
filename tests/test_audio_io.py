import numpy as np
import pytest
import soundfile as sf

from audio_mastering.audio_io import AudioImportError, file_sha256, load_audio, to_stereo

SR = 44100


def test_import_wav_is_float32_stereo_and_source_untouched(wav_file):
    before = file_sha256(wav_file)
    mtime = wav_file.stat().st_mtime_ns
    audio = load_audio(wav_file)
    assert audio.samples.dtype == np.float32
    assert audio.samples.shape[1] == 2
    assert audio.sample_rate == SR
    assert audio.sha256 == before
    assert file_sha256(wav_file) == before and wav_file.stat().st_mtime_ns == mtime


def test_import_flac_and_mono(tmp_path):
    mono = (0.3 * np.sin(2 * np.pi * 440 * np.arange(SR * 2) / SR)).astype(np.float32)
    path = tmp_path / "mono.flac"
    sf.write(path, mono, SR, subtype="PCM_24")
    audio = load_audio(path)
    assert audio.source_channels == 1
    assert np.allclose(audio.samples[:, 0], audio.samples[:, 1])
    assert "Mono" in audio.info()["channel_configuration"]


def test_multichannel_rejected(tmp_path):
    with pytest.raises(AudioImportError):
        to_stereo(np.zeros((100, 6)))


def test_missing_and_too_short(tmp_path):
    with pytest.raises(AudioImportError):
        load_audio(tmp_path / "nope.wav")
    path = tmp_path / "short.wav"
    sf.write(path, np.zeros((1000, 2)), SR)
    with pytest.raises(AudioImportError):
        load_audio(path)


@pytest.mark.ffmpeg
def test_import_mp3_through_ffmpeg(tmp_path, wav_file):
    import subprocess

    from audio_mastering import ffmpeg_manager

    mp3 = tmp_path / "Song.mp3"
    subprocess.run([ffmpeg_manager.find_ffmpeg(), "-y", "-loglevel", "error", "-i", str(wav_file), "-b:a", "192k",
                    str(mp3)], check=True)
    audio = load_audio(mp3)
    assert audio.samples.shape[1] == 2
    assert abs(audio.duration - 24.0) < 0.1
    assert audio.notes
