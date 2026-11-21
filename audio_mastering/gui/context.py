"""Shared state and signals connecting the workspaces."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..session import MasteringSession
from ..settings import Preferences, ProfileStore, save_preferences
from .player import PlayerController
from .theme_manager import theme_manager
from .workers import JobRunner


class AppContext(QObject):
    source_loaded = Signal()
    reference_changed = Signal()
    results_changed = Signal()
    selection_changed = Signal(str)
    approval_changed = Signal()
    export_finished = Signal(object)
    navigate = Signal(str)
    show_group = Signal(str)
    log = Signal(str, str)          # level, message
    status = Signal(str)

    def __init__(self, prefs: Preferences, open_audio_device: bool = True, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.profiles = ProfileStore()
        self.session = MasteringSession()
        self.player = PlayerController(self, open_device=open_audio_device)
        self.player.preferred_device = prefs.audio_device
        self.player.engine.set_loudness_matched(prefs.loudness_matched)
        self.runner = JobRunner(self)
        self.theme = theme_manager()

    def save_prefs(self) -> None:
        try:
            save_preferences(self.prefs)
        except OSError as exc:
            self.log.emit("warning", f"Could not save preferences: {exc}")

    def refresh_player_sources(self) -> None:
        s = self.session
        if s.source is None:
            self.player.set_sources(None, 44100, {}, {})
            return
        masters = {label: r.audio for label, r in s.results.items()}
        loud = {"Original": s.analysis.integrated_lufs} if s.analysis else {}
        loud.update({label: r.metrics["integrated_lufs"] for label, r in s.results.items()})
        self.player.set_sources(s.source.samples, s.source.sample_rate, masters, loud, s.selected_label)

    def select_master(self, label: str) -> None:
        if label in self.session.results:
            self.session.select(label)
            self.player.select_master(label)
            self.selection_changed.emit(label)
            self.approval_changed.emit()
