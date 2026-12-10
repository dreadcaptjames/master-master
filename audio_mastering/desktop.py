"""Platform integration: application icon, taskbar identity and Linux launcher."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID, APP_NAME, __version__, paths

WINDOWS_APP_ID = "AudioMastering.Desktop.1"


def icon_path(size: int = 256) -> Path:
    d = paths.icons_dir()
    if sys.platform == "win32" and (d / "app.ico").exists():
        return d / "app.ico"
    candidate = d / f"app_{size}.png"
    return candidate if candidate.exists() else d / "app.png"


def prepare_process() -> None:
    """Call before creating the QApplication."""
    if sys.platform == "win32":
        try:
            import ctypes

            # Own taskbar identity so Windows shows our icon instead of python.exe's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
        except Exception:
            pass
    if sys.platform.startswith("linux") and not os.environ.get("QT_QPA_PLATFORM"):
        # Prefer native Wayland when available, fall back to X11 (xcb) automatically.
        if os.environ.get("WAYLAND_DISPLAY"):
            os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")


def desktop_entry(exec_command: str, icon: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "GenericName=Audio Mastering\n"
        "Comment=Analyse, master and verify finished audio mixes offline\n"
        f"Exec={exec_command} %f\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;\n"
        "MimeType=audio/wav;audio/x-wav;audio/flac;audio/x-aiff;audio/mpeg;audio/mp4;\n"
        f"StartupWMClass={APP_ID}\n"
        f"X-AppVersion={__version__}\n"
    )


def install_linux_desktop_entry(exec_command: str | None = None, home: Path | None = None) -> list[Path]:
    """Install a per-user launcher and icon (no root required)."""
    home = home or Path.home()
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if home == Path.home() and xdg and os.path.isabs(xdg):
        data = Path(xdg)
    else:
        data = home / ".local" / "share"
    apps = data / "applications"
    icons = data / "icons" / "hicolor" / "256x256" / "apps"
    apps.mkdir(parents=True, exist_ok=True)
    icons.mkdir(parents=True, exist_ok=True)
    if exec_command is None:
        if getattr(sys, "frozen", False):
            exec_command = f'"{sys.executable}"'
        else:
            exec_command = f'"{sys.executable}" -m audio_mastering'
    icon_target = icons / f"{APP_ID}.png"
    icon_target.write_bytes(icon_path(256).read_bytes())
    entry = apps / f"{APP_ID}.desktop"
    entry.write_text(desktop_entry(exec_command, APP_ID), encoding="utf-8")
    return [entry, icon_target]
