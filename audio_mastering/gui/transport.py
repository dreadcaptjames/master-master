"""Transport controls: play/pause/stop, position, A/B switching, device selection."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from .player import ORIGINAL, PlayerController
from .waveform import format_time


class TransportBar(QWidget):
    device_selected = Signal(str)

    def __init__(self, player: PlayerController, show_devices: bool = True, parent=None):
        super().__init__(parent)
        self.player = player
        self._updating = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 4)
        outer.setSpacing(6)
        self.rows = [QHBoxLayout(), QHBoxLayout(), QHBoxLayout()]
        for row in self.rows:
            row.setSpacing(8)
            outer.addLayout(row)
        self.show_devices = show_devices
        self.play_btn = QPushButton("Play")
        self.play_btn.setProperty("role", "primary")
        self.play_btn.setToolTip("Play / pause (Space)")
        self.play_btn.setMinimumWidth(70)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setToolTip("Stop and return to the start")
        self.time_label = QLabel("0:00.0 / 0:00.0")
        self.time_label.setMinimumWidth(118)
        self.time_label.setAlignment(Qt.AlignCenter)
        self.time_label.setProperty("role", "pill")
        self.orig_btn = QPushButton("Original")
        self.master_btn = QPushButton("Master")
        for b in (self.orig_btn, self.master_btn):
            b.setCheckable(True)
        self.orig_btn.setToolTip("Listen to the unprocessed mix (A toggles; position is kept; 60 ms crossfade)")
        self.master_btn.setToolTip("Listen to the selected master (position is kept; 60 ms crossfade)")
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        grp.addButton(self.orig_btn)
        grp.addButton(self.master_btn)
        self.master_combo = QComboBox()
        self.master_combo.setToolTip("Master or candidate used for the 'Master' side of the comparison")
        self.master_combo.setMinimumWidth(130)
        self.match_box = QCheckBox("Match loudness")
        self.match_box.setToolTip("Turn louder versions down (attenuation only) to the loudness of the quietest, "
                                  "so the louder version does not automatically sound better.")
        self.match_box.setChecked(True)
        self.device_label = QLabel("Output")
        self.device_combo = QComboBox()
        self.device_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.device_combo.setMinimumContentsLength(10)
        self.device_combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.device_combo.setToolTip("Audio output device")
        self.refresh_btn = QToolButton()
        self.refresh_btn.setText("⟳")
        self.refresh_btn.setToolTip("Refresh the list of audio output devices")
        if not show_devices:
            for w in (self.device_label, self.device_combo, self.refresh_btn):
                w.hide()
        self._mode = None
        self._arrange(wide=True)
        self.play_btn.clicked.connect(player.toggle)
        self.stop_btn.clicked.connect(player.stop)
        self.orig_btn.clicked.connect(lambda: player.show_original(True))
        self.master_btn.clicked.connect(lambda: player.show_original(False))
        self.master_combo.currentTextChanged.connect(self._on_master_combo)
        self.match_box.toggled.connect(player.set_loudness_matched)
        self.device_combo.activated.connect(lambda i: self.device_selected.emit(self.device_combo.itemText(i)))
        self.refresh_btn.clicked.connect(player.refresh_devices)
        player.position_changed.connect(self._on_position)
        player.state_changed.connect(self._on_state)
        player.sources_changed.connect(self._on_sources)
        player.source_changed.connect(self._on_source)
        player.master_changed.connect(self._on_master_changed)
        player.devices_changed.connect(self._on_devices)
        self._on_sources()
        self._on_devices()
        from .theme_manager import theme_manager

        theme_manager().changed.connect(self._refresh_icons)
        self._refresh_icons()

    WIDE_THRESHOLD = 620

    def _arrange(self, wide: bool) -> None:
        """Two rows when there is room, three rows in narrow columns."""
        if self._mode == wide:
            return
        self._mode = wide
        for row in self.rows:
            while row.count():
                row.takeAt(0)
        devices = [self.device_label, self.device_combo, self.refresh_btn] if self.show_devices else []
        if wide:
            layout = [[self.play_btn, self.stop_btn, self.time_label, self.orig_btn, self.master_btn, self.master_combo, None],
                      [self.match_box, None, *devices], []]
        else:
            layout = [[self.play_btn, self.stop_btn, self.time_label, None],
                      [self.orig_btn, self.master_btn, self.master_combo, None],
                      [self.match_box, None, *devices]]
        for row, items in zip(self.rows, layout):
            for w in items:
                if w is None:
                    row.addStretch(1)
                else:
                    row.addWidget(w)

    def resizeEvent(self, event):
        self._arrange(event.size().width() >= self.WIDE_THRESHOLD)
        super().resizeEvent(event)

    def _on_master_combo(self, text: str) -> None:
        if not self._updating and text:
            self.player.select_master(text)

    def _on_position(self, seconds: float) -> None:
        self.time_label.setText(f"{format_time(seconds, True)} / {format_time(self.player.engine.duration, True)}")

    def _on_state(self, playing: bool) -> None:
        from .icons import icon

        self.play_btn.setText("Pause" if playing else "Play")
        self.play_btn.setIcon(icon("pause" if playing else "play", "accent_text", 14, None))

    def _refresh_icons(self) -> None:
        from .icons import icon

        self._on_state(self.player.engine.playing)
        self.stop_btn.setIcon(icon("stop", "button_text", 14, None))
        self.refresh_btn.setIcon(icon("refresh", "button_text", 16, None))
        self.refresh_btn.setText("")

    def _on_sources(self) -> None:
        self._updating = True
        labels = self.player.master_labels
        self.master_combo.clear()
        self.master_combo.addItems(labels)
        if self.player.master_label in labels:
            self.master_combo.setCurrentText(self.player.master_label)
        self._updating = False
        has = self.player.has_audio
        for w in (self.play_btn, self.stop_btn, self.orig_btn):
            w.setEnabled(has)
        self.master_btn.setEnabled(bool(labels))
        self.master_combo.setEnabled(len(labels) > 1)
        self.match_box.blockSignals(True)
        self.match_box.setChecked(self.player.engine.loudness_matched)
        self.match_box.blockSignals(False)
        self._on_source(self.player.engine.active or "")
        self._on_position(self.player.engine.position_seconds)

    def _on_source(self, key: str) -> None:
        self.orig_btn.setChecked(key == ORIGINAL)
        self.master_btn.setChecked(bool(key) and key != ORIGINAL)

    def _on_master_changed(self, label: str) -> None:
        self._updating = True
        self.master_combo.setCurrentText(label)
        self._updating = False

    def _on_devices(self) -> None:
        current = self.player.preferred_device
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        names = [d.name for d in self.player.devices] or ["System default output"]
        self.device_combo.addItems(names)
        if current in names:
            self.device_combo.setCurrentText(current)
        self.device_combo.blockSignals(False)
