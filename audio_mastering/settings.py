"""Persistent application preferences and user mastering profiles."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Optional

from . import paths
from .engine import PROFILES, MasteringSettings

PREFS_FILE = "preferences.json"
PROFILES_FILE = "profiles.json"


@dataclass
class Preferences:
    theme: str = "Dark Navy"
    accent_color: str = ""            # empty = theme default
    waveform_color: str = ""
    meter_color: str = ""
    density: str = "comfortable"      # comfortable | compact
    text_scale: float = 100.0         # percent
    contrast: str = "normal"          # normal | increased
    animations: bool = True
    mastering: dict = field(default_factory=lambda: MasteringSettings().to_dict())
    export_formats: list = field(default_factory=lambda: ["wav24"])
    export_sample_rate: int = 0       # 0 = source rate
    export_dither: bool = True
    export_overwrite: str = "ask"     # ask | suffix | replace
    output_directory: str = ""
    audio_device: str = ""
    loudness_matched: bool = True
    splitter_states: dict = field(default_factory=dict)
    last_workspace: str = "Mastering"
    last_import_directory: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Preferences":
        names = {f.name for f in fields(cls)}
        prefs = cls(**{k: v for k, v in (data or {}).items() if k in names})
        prefs.validate()
        return prefs

    def validate(self) -> None:
        if self.density not in ("comfortable", "compact"):
            self.density = "comfortable"
        if self.contrast not in ("normal", "increased"):
            self.contrast = "normal"
        try:
            self.text_scale = float(min(150.0, max(80.0, float(self.text_scale))))
        except (TypeError, ValueError):
            self.text_scale = 100.0
        if self.export_overwrite not in ("ask", "suffix", "replace"):
            self.export_overwrite = "ask"
        from .export import FORMATS

        self.export_formats = [f for f in (self.export_formats or []) if f in FORMATS] or ["wav24"]
        if not isinstance(self.mastering, dict):
            self.mastering = MasteringSettings().to_dict()
        if not isinstance(self.splitter_states, dict):
            self.splitter_states = {}

    def mastering_settings(self) -> MasteringSettings:
        return MasteringSettings.from_dict(self.mastering)

    def to_dict(self) -> dict:
        return asdict(self)


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_preferences(directory: Optional[Path] = None) -> Preferences:
    path = (directory or paths.config_dir()) / PREFS_FILE
    try:
        return Preferences.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return Preferences()


def save_preferences(prefs: Preferences, directory: Optional[Path] = None) -> None:
    prefs.validate()
    _atomic_write((directory or paths.config_dir()) / PREFS_FILE, prefs.to_dict())


class ProfileStore:
    """Built-in profiles plus user-saved custom profiles."""

    def __init__(self, directory: Optional[Path] = None):
        self.path = (directory or paths.config_dir()) / PROFILES_FILE
        self.custom: dict[str, dict] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.custom = {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def names(self) -> list[str]:
        return list(PROFILES) + sorted(self.custom)

    def is_builtin(self, name: str) -> bool:
        return name in PROFILES

    def get(self, name: str, base: Optional[MasteringSettings] = None) -> MasteringSettings:
        if name in self.custom:
            s = MasteringSettings.from_dict(self.custom[name])
            s.profile = name
            return s
        from .engine import settings_for_profile

        return settings_for_profile(name if name in PROFILES else "Balanced", base)

    def save(self, name: str, settings: MasteringSettings) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Profile name is empty.")
        if name in PROFILES:
            raise ValueError("Built-in profiles cannot be overwritten; choose another name.")
        data = settings.copy(profile=name).to_dict()
        self.custom[name] = data
        _atomic_write(self.path, self.custom)

    def delete(self, name: str) -> None:
        if name in self.custom:
            del self.custom[name]
            _atomic_write(self.path, self.custom)
