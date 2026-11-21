import os
import shutil
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from audio_mastering import export, ffmpeg_manager
from audio_mastering.export import ExportRequest, export_master
from audio_mastering.jobs import CancelToken, Progress

SR = 44100


@pytest.fixture()
def master_audio(programme_master):
    return programme_master.audio


def request(dest: Path, audio, formats, **kw) -> ExportRequest:
    return ExportRequest(audio=audio, sample_rate=SR, base_name="Song", destination=dest, formats=formats,
                         ceiling_dbtp=-1.0, ffmpeg=ffmpeg_manager.find_ffmpeg(), **kw)


def test_wav_formats_and_clean_destination(tmp_path, master_audio):
    dest = tmp_path / "Masters"
    dest.mkdir()
    (dest / "notes.txt").write_text("keep me", encoding="utf-8")
    session_dir = tmp_path / "session"
    out = export_master(request(dest, master_audio, ["wav16", "wav24", "wav32f"]), session_dir)
    assert out.status == "published", out.errors
    names = sorted(p.name for p in dest.iterdir())
    assert names == ["Song_MASTER_16bit.wav", "Song_MASTER_24bit.wav", "Song_MASTER_32float.wav", "notes.txt"]
    assert (dest / "notes.txt").read_text(encoding="utf-8") == "keep me"
    info16 = sf.info(dest / "Song_MASTER_16bit.wav")
    info24 = sf.info(dest / "Song_MASTER_24bit.wav")
    info32 = sf.info(dest / "Song_MASTER_32float.wav")
    assert (info16.subtype, info24.subtype, info32.subtype) == ("PCM_16", "PCM_24", "FLOAT")
    assert info16.samplerate == SR and info16.frames == len(master_audio)
    assert all(r.passed for r in out.reports)
    # no reports, logs or temporary files leak into the destination or remain in staging
    assert not list((session_dir / "exports").glob("*/"))
    data32, _ = sf.read(dest / "Song_MASTER_32float.wav", dtype="float32")
    assert np.array_equal(data32, master_audio)


def test_single_wav_has_plain_name_and_dither(tmp_path, master_audio):
    dest = tmp_path / "out"
    dest.mkdir()
    out = export_master(request(dest, master_audio, ["wav16"]), tmp_path / "s")
    assert [p.name for p in dest.iterdir()] == ["Song_MASTER.wav"]
    data, _ = sf.read(dest / "Song_MASTER.wav", dtype="float64")
    err = data - master_audio
    assert 0 < np.std(err) < 2 / 32768          # quantisation + TPDF dither noise, not truncation
    no_dither = export.quantize(master_audio, 16) / 32768.0
    assert not np.allclose(data, no_dither)


def test_sample_rate_preserved_unless_requested(tmp_path, master_audio):
    dest = tmp_path / "out"
    dest.mkdir()
    out = export_master(request(dest, master_audio, ["wav24"], output_sample_rate=48000), tmp_path / "s")
    assert out.status == "published"
    assert sf.info(dest / "Song_MASTER.wav").samplerate == 48000


def test_existing_files_are_never_silently_replaced(tmp_path, master_audio):
    dest = tmp_path / "out"
    dest.mkdir()
    (dest / "Song_MASTER.wav").write_bytes(b"previous approved master")
    out = export_master(request(dest, master_audio, ["wav24"], overwrite=export.OVERWRITE_SUFFIX), tmp_path / "s")
    assert out.status == "published"
    assert (dest / "Song_MASTER.wav").read_bytes() == b"previous approved master"
    assert (dest / "Song_MASTER (2).wav").exists()
    with pytest.raises(export.ExportError):
        export_master(request(dest, master_audio, ["wav24"], overwrite=export.OVERWRITE_CANCEL), tmp_path / "s")


def test_replace_backs_up_and_restore_brings_back(tmp_path, master_audio):
    dest = tmp_path / "out"
    dest.mkdir()
    (dest / "Song_MASTER.wav").write_bytes(b"old")
    out = export_master(request(dest, master_audio, ["wav24"], overwrite=export.OVERWRITE_REPLACE), tmp_path / "s")
    assert out.status == "published" and out.backups
    assert Path(out.backups[0]["backup"]).read_bytes() == b"old"
    assert sf.info(dest / "Song_MASTER.wav").frames == len(master_audio)
    restored = export.restore_last_replaced()
    assert str(dest / "Song_MASTER.wav") in restored
    assert (dest / "Song_MASTER.wav").read_bytes() == b"old"


def test_cancellation_leaves_destination_unchanged(tmp_path, master_audio):
    dest = tmp_path / "out"
    dest.mkdir()
    (dest / "Song_MASTER.wav").write_bytes(b"keep")
    token = CancelToken()
    seen = []

    def cb(fraction, message):
        seen.append(message)
        if len(seen) == 2:
            token.cancel()

    out = export_master(request(dest, master_audio, ["wav24", "wav16"], overwrite=export.OVERWRITE_REPLACE),
                        tmp_path / "s", Progress(cb, cancel=token))
    assert out.status == "cancelled"
    assert sorted(p.name for p in dest.iterdir()) == ["Song_MASTER.wav"]
    assert (dest / "Song_MASTER.wav").read_bytes() == b"keep"
    assert not any((tmp_path / "s" / "exports").glob("*/"))


def test_publication_failure_rolls_back(tmp_path, master_audio, monkeypatch):
    dest = tmp_path / "out"
    dest.mkdir()
    (dest / "Song_MASTER_24bit.wav").write_bytes(b"old24")
    real_replace = os.replace
    real_copy = shutil.copyfile
    count = {"n": 0}

    def flaky(src, dst, *a, **k):
        count["n"] += 1
        if count["n"] == 2:
            raise OSError("disk full")
        return real_replace(src, dst) if not k and not a else real_replace(src, dst)

    def flaky_copy(src, dst, *a, **k):
        count["n"] += 1
        if count["n"] == 2:
            raise OSError("disk full")
        return real_copy(src, dst)

    monkeypatch.setattr(export.os, "replace", flaky)
    monkeypatch.setattr(export.shutil, "copyfile", flaky_copy)
    out = export_master(request(dest, master_audio, ["wav16", "wav24"], overwrite=export.OVERWRITE_REPLACE),
                        tmp_path / "s")
    assert out.status == "failed"
    assert sorted(p.name for p in dest.iterdir()) == ["Song_MASTER_24bit.wav"]
    assert (dest / "Song_MASTER_24bit.wav").read_bytes() == b"old24"


def test_validation_failure_publishes_nothing(tmp_path, master_audio, monkeypatch):
    from audio_mastering import quality_control

    dest = tmp_path / "out"
    dest.mkdir()
    real = quality_control.verify_file

    def failing(*a, **k):
        rep = real(*a, **k)
        rep.checks.append(quality_control.Check("forced", "fail", "forced failure"))
        return rep

    monkeypatch.setattr(export, "verify_file", failing)
    out = export_master(request(dest, master_audio, ["wav24"]), tmp_path / "s")
    assert out.status == "validation_failed"
    assert list(dest.iterdir()) == []


@pytest.mark.ffmpeg
def test_mp3_and_m4a_encode_decode_and_validate(tmp_path, master_audio):
    dest = tmp_path / "out"
    dest.mkdir()
    out = export_master(request(dest, master_audio, ["wav24", "mp3", "m4a"]), tmp_path / "s")
    assert out.status == "published", out.errors
    assert sorted(p.name for p in dest.iterdir()) == ["Song_MASTER.m4a", "Song_MASTER.mp3", "Song_MASTER.wav"]
    by_fmt = {r.format_key: r for r in out.reports}
    for key in ("mp3", "m4a"):
        rep = by_fmt[key]
        checks = {c.name: c for c in rep.checks}
        assert checks["decode"].status == "pass"
        assert checks["channels"].status == "pass"
        assert checks["duration"].status in ("pass", "warn")
        assert checks["silence"].status == "pass"
        assert "true_peak_dbtp" in rep.measurements          # encoded overshoot is measured and reported
        assert rep.measurements["aligned_snr_db"] > 12
    assert by_fmt["mp3"].measurements["file_size_bytes"] > 24 * 300_000 / 8 * 0.8


def test_planned_names_and_sanitising():
    req = ExportRequest(audio=np.zeros((10, 2)), sample_rate=SR, base_name='My:Song/"Mix"', destination=Path("."),
                        formats=["wav24", "mp3"])
    names = [n for _, n in export.planned_names(req)]
    assert names == ["My_Song__Mix__MASTER.wav", "My_Song__Mix__MASTER.mp3"]
