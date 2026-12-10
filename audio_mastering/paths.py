"""Platform-specific locations for preferences, the private workspace and tools.

Nothing in these directories is ever written to a user-selected output folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID, ORG_NAME

_ENV_OVERRIDE = "AUDIO_MASTERING_HOME"


def _base_override() -> Path | None:
    value = os.environ.get(_ENV_OVERRIDE)
    return Path(value) if value else None


def config_dir() -> Path:
    """Directory holding user preferences and saved profiles."""
    override = _base_override()
    if override:
        path = override / "config"
    elif sys.platform == "win32":
        path = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / ORG_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / ORG_NAME
    else:
        path = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    """Root of the private application workspace (reports, caches, staging)."""
    override = _base_override()
    if override:
        path = override / "data"
    elif sys.platform == "win32":
        path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / ORG_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / ORG_NAME / "Data"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def workspace_dir() -> Path:
    path = data_dir() / "workspace"
    path.mkdir(parents=True, exist_ok=True)
    return path


def tools_dir() -> Path:
    path = data_dir() / "tools"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resource_root() -> Path:
    """Location of bundled read-only resources (assets/).

    Works from a source checkout and from a PyInstaller bundle.
    """
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        return Path(frozen_root)
    return Path(__file__).resolve().parent.parent


def assets_dir() -> Path:
    return resource_root() / "assets"


def themes_dir() -> Path:
    return assets_dir() / "themes"


def icons_dir() -> Path:
    return assets_dir() / "icons"
