import gzip
import hashlib
import io
import json
import re
import sys

import pytest

from audio_mastering import ffmpeg_manager, paths


def test_manifest_is_complete_and_pinned():
    m = ffmpeg_manager.load_manifest()
    assert set(m["platforms"]) >= {"linux-x64", "linux-arm64", "darwin-x64", "darwin-arm64", "win32-x64"}
    for key, entry in m["platforms"].items():
        assert entry["url"].startswith("https://")
        assert re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]), key
        assert entry["size"] > 1_000_000
        assert entry["binary"] == ("ffmpeg.exe" if key.startswith("win") else "ffmpeg")


@pytest.mark.parametrize("plat,machine,expected", [
    ("linux", "x86_64", "linux-x64"), ("linux", "aarch64", "linux-arm64"), ("darwin", "arm64", "darwin-arm64"),
    ("darwin", "x86_64", "darwin-x64"), ("win32", "AMD64", "win32-x64"), ("linux", "riscv64", None),
])
def test_platform_key(monkeypatch, plat, machine, expected):
    monkeypatch.setattr(ffmpeg_manager.sys, "platform", plat)
    monkeypatch.setattr(ffmpeg_manager.platform, "machine", lambda: machine)
    assert ffmpeg_manager.platform_key() == expected


def test_unsupported_architecture_has_clear_error(monkeypatch):
    monkeypatch.setattr(ffmpeg_manager, "platform_key", lambda: None)
    with pytest.raises(ffmpeg_manager.FFmpegInstallError, match="No verified FFmpeg build"):
        ffmpeg_manager.download_plan()


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _fake_manifest(payload: bytes, digest: str) -> dict:
    key = ffmpeg_manager.platform_key() or "linux-x64"
    return {"version": "test", "license": "test", "platforms": {key: {
        "url": "https://example.invalid/ffmpeg.gz", "sha256": digest, "size": len(payload), "archive": "gzip",
        "binary": ffmpeg_manager.exe_name()}}}


def test_checksum_mismatch_installs_nothing(monkeypatch):
    if ffmpeg_manager.platform_key() is None:
        pytest.skip("platform has no download entry")
    ffmpeg_manager.uninstall_private()
    payload = gzip.compress(b"not ffmpeg")
    manifest = _fake_manifest(payload, "0" * 64)
    with pytest.raises(ffmpeg_manager.FFmpegInstallError, match="Checksum mismatch"):
        ffmpeg_manager.install(manifest=manifest, opener=lambda url: _FakeResponse(payload))
    assert not ffmpeg_manager.private_binary().exists()
    assert not any((paths.tools_dir() / "download").glob("*.part"))


@pytest.mark.posix_only
def test_verified_install_into_private_tools(monkeypatch):
    if ffmpeg_manager.platform_key() is None:
        pytest.skip("platform has no download entry")
    ffmpeg_manager.uninstall_private()
    script = b"#!/bin/sh\nif [ \"$2\" = \"-encoders\" ]; then echo ' A..... libmp3lame mp3'; echo ' A..... aac AAC'; " \
             b"else echo 'ffmpeg version 9.9-test'; fi\n"
    payload = gzip.compress(script)
    manifest = _fake_manifest(payload, hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(ffmpeg_manager.shutil, "which", lambda name: None)   # pretend no system FFmpeg
    monkeypatch.delenv("AUDIO_MASTERING_FFMPEG", raising=False)
    progress = []
    st = ffmpeg_manager.install(lambda f, m: progress.append(f), manifest=manifest,
                                opener=lambda url: _FakeResponse(payload))
    assert st.source == "private" and st.version == "9.9-test" and st.has_mp3 and st.has_aac
    assert ffmpeg_manager.private_binary().exists()
    info = json.loads((ffmpeg_manager.private_install_dir() / "INSTALLED.json").read_text(encoding="utf-8"))
    assert info["sha256"] == hashlib.sha256(payload).hexdigest()
    assert progress[-1] == 1.0
    ffmpeg_manager.uninstall_private()
    assert not ffmpeg_manager.private_binary().exists()


def test_status_reports_why_needed(monkeypatch):
    monkeypatch.setattr(ffmpeg_manager.shutil, "which", lambda name: None)
    monkeypatch.delenv("AUDIO_MASTERING_FFMPEG", raising=False)
    ffmpeg_manager.uninstall_private()
    st = ffmpeg_manager.status(refresh=True)
    assert not st.available
    assert "MP3" in st.describe() and "M4A" in st.describe()
    ffmpeg_manager.status(refresh=True)
    assert sys.platform  # keep linters quiet
