"""Shared fixtures. Every test session uses a private, temporary application home."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_HOME = tempfile.mkdtemp(prefix="am-test-home-")
os.environ["AUDIO_MASTERING_HOME"] = _HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from audio_mastering import testsignals  # noqa: E402

SR = 44100


def pytest_collection_modifyitems(config, items):
    plat = sys.platform
    for item in items:
        if "linux_only" in item.keywords and not plat.startswith("linux"):
            item.add_marker(pytest.mark.skip(reason="Linux-only test"))
        if "windows_only" in item.keywords and plat != "win32":
            item.add_marker(pytest.mark.skip(reason="Windows-only test"))
        if "macos_only" in item.keywords and plat != "darwin":
            item.add_marker(pytest.mark.skip(reason="macOS-only test"))
        if "posix_only" in item.keywords and plat == "win32":
            item.add_marker(pytest.mark.skip(reason="POSIX shell test (not run on Windows)"))
        if "ffmpeg" in item.keywords:
            from audio_mastering import ffmpeg_manager

            if not ffmpeg_manager.status().available:
                item.add_marker(pytest.mark.skip(reason="FFmpeg not available"))
        if "packaging" in item.keywords and os.environ.get("RUN_PACKAGING_TESTS") != "1":
            item.add_marker(pytest.mark.skip(reason="Packaging test is opt-in (set RUN_PACKAGING_TESTS=1)"))


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_HOME, ignore_errors=True)


@pytest.fixture(scope="session")
def programme() -> np.ndarray:
    """Synthetic recording: quiet, loud, dense and transient-heavy sections (6 s each)."""
    return testsignals.generate_programme(SR, 6.0)


@pytest.fixture(scope="session")
def programme_analysis(programme):
    from audio_mastering.analysis import analyze

    return analyze(programme, SR)


@pytest.fixture(scope="session")
def programme_master(programme, programme_analysis):
    from audio_mastering.engine import MasteringSettings, master

    s = MasteringSettings(adaptive_revisions=False, generate_candidates=False)
    return master(programme, SR, s, programme_analysis)


@pytest.fixture()
def wav_file(tmp_path, programme) -> Path:
    import soundfile as sf

    path = tmp_path / "Song.wav"
    sf.write(path, programme, SR, subtype="PCM_24")
    return path


@pytest.fixture(scope="session")
def qapp():
    try:
        from PySide6.QtWidgets import QApplication
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PySide6 unavailable: {exc}")
    try:
        app = QApplication.instance() or QApplication([sys.argv[0]])
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Qt platform could not start: {exc}")
    return app
