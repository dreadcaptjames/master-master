"""Environment diagnostics shown in the GUI and printed by scripts/diagnostics.py."""

from __future__ import annotations

import platform
import sys


def collect() -> dict:
    from . import __version__, ffmpeg_manager, paths

    info = {
        "application_version": __version__,
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "frozen": bool(getattr(sys, "frozen", False)),
        "platform": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "config_dir": str(paths.config_dir()),
        "workspace_dir": str(paths.data_dir()),
        "resources": str(paths.resource_root()),
    }
    for mod in ("numpy", "scipy", "soundfile", "pyloudnorm", "miniaudio", "PySide6"):
        try:
            module = __import__(mod)
            info[mod] = getattr(module, "__version__", "installed")
        except Exception as exc:  # report, never fail
            info[mod] = f"unavailable ({exc.__class__.__name__})"
    try:
        import soundfile

        info["libsndfile"] = soundfile.__libsndfile_version__
    except Exception:
        pass
    try:
        from PySide6 import QtCore

        info["qt"] = QtCore.qVersion()
    except Exception:
        pass
    st = ffmpeg_manager.status()
    info["ffmpeg"] = st.describe()
    try:
        import miniaudio

        info["audio_backends"] = ", ".join(str(b.name) for b in miniaudio.get_enabled_backends())
    except Exception as exc:
        info["audio_backends"] = f"unavailable ({exc})"
    return info


def as_text() -> str:
    return "\n".join(f"{k}: {v}" for k, v in collect().items())
