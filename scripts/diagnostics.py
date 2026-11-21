#!/usr/bin/env python3
"""Print environment diagnostics: versions, paths, FFmpeg, audio backends and devices, Qt platform."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    from audio_mastering.diagnostics import collect

    ok = True
    for key, value in collect().items():
        print(f"{key:>22}: {value}")
        if "unavailable" in str(value):
            ok = False
    try:
        from audio_mastering.audition import AudioEngine, PlaybackDevice

        devices = PlaybackDevice(AudioEngine()).list_devices()
        print(f"{'output devices':>22}: " + "; ".join(d.name for d in devices))
    except Exception as exc:
        print(f"{'output devices':>22}: error {exc}")
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", ""))
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])
        print(f"{'qt platform':>22}: {app.platformName()}")
    except Exception as exc:
        print(f"{'qt platform':>22}: failed ({exc}); on Linux install libEGL, libxkbcommon and fontconfig")
        ok = False
    print("\nDiagnostics " + ("OK" if ok else "found problems (see above)"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
