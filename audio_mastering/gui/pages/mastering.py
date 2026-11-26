"""Mastering workspace: import, intent, waveform, transport, spectrum, chain and execution."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QVBoxLayout, QWidget)

from ...audio_io import SUPPORTED_EXTENSIONS
from ...engine import PROFILES, SLIDER_RANGES, MasteringSettings
from ...spectrum import SpectrumAnalyzer
from ..chain_view import ChainView
from ..context import AppContext
from ..spectrum_view import SpectrumView
from ..transport import TransportBar
from ..waveform import WaveformView, format_time
from ..icons import severity_icon
from ..widgets import DataTable, ParameterSlider, group, hbox, label

AUDIO_FILTER = "Audio files (" + " ".join(f"*{e}" for e in SUPPORTED_EXTENSIONS) + ");;All files (*)"

PROFILE_DESCRIPTIONS = {
    "Dynamic": "Around -15 LUFS. Light processing that keeps transients and contrast.",
    "Balanced": "Around -13 LUFS. A compromise between dynamics, clarity and loudness.",
    "Loud": "Around -10 LUFS. Denser and louder, still within the configured safety limits.",
}

SLIDER_INFO = {
    "target_lufs": ("Target loudness", 0.5, 1, "Integrated loudness the engine aims for. It is a goal, not a "
                    "requirement: the target is missed deliberately if reaching it would need excessive limiting."),
    "true_peak_ceiling": ("True-peak ceiling", 0.1, 1, "Maximum inter-sample peak level of the master (4x oversampled "
                          "measurement). -1 dBTP leaves headroom for MP3/AAC encoding."),
    "max_limiter_gr": ("Maximum limiting", 0.5, 1, "Most gain reduction the final limiter may apply (99.5th "
                       "percentile over the song). Lower values protect transients."),
    "compression_strength": ("Compression strength", 5.0, 0, "Scales broadband and multiband compression when "
                             "analysis calls for it. 0% disables compression entirely."),
    "reference_influence": ("Reference EQ influence", 5.0, 0, "How far the broad tonal balance moves toward the "
                            "reference track (bounded). Requires a reference."),
    "tonal_character": ("Tonal character", 5.0, 0, "Gentle shelving EQ. Centre is neutral (stage bypassed). Warmer "
                        "softens highs (up to -1.5 dB) and adds slight low warmth (+0.5 dB); Brighter does the opposite."),
    "enhancement_amount": ("Enhancement amount", 5.0, 0, "Amount of subtle harmonic saturation above 150 Hz. "
                           "Only used when harmonic enhancement is enabled."),
}


def _character_fmt(v: float) -> str:
    if abs(v) < 1e-9:
        return "Neutral"
    return f"{abs(v):.0f}% {'brighter' if v > 0 else 'warmer'}"


class MasteringPage(QWidget):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._loading_settings = False
        self.analyzer = SpectrumAnalyzer(44100)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        outer.addWidget(self.splitter)
        self.splitter.addWidget(self._build_left())
        self.splitter.addWidget(self._build_center())
        self.splitter.addWidget(self._build_right())
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([350, 900, 360])
        self._connect()
        self.load_settings(ctx.prefs.mastering_settings())
        self._spectrum_timer = QTimer(self)
        self._spectrum_timer.setInterval(33)
        self._spectrum_timer.timeout.connect(self._update_spectrum)
        self._spectrum_timer.start()
        self.refresh_results()

    # ------------------------------------------------------------------ layout
    def _build_left(self) -> QWidget:
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(12)
        self.import_btn = QPushButton("Import Mix…")
        self.import_btn.setProperty("role", "primary")
        self.import_btn.setToolTip("Open a finished stereo mix (WAV, AIFF, FLAC; MP3/M4A with FFmpeg). "
                                   "The original file is never modified.")
        self.source_label = label("No mix loaded.", "muted", wrap=True)
        lay.addWidget(group("Source Mix", self.import_btn, self.source_label))
        self.ref_btn = QPushButton("Import Reference…")
        self.ref_btn.setToolTip("Optional professionally mastered track used for bounded tonal comparison.")
        self.ref_clear = QPushButton("Clear")
        self.ref_label = label("No reference loaded (optional).", "muted", wrap=True)
        lay.addWidget(group("Reference Track", hbox(self.ref_btn, self.ref_clear), self.ref_label))
        self.ref_hint = label("Load a reference track to enable Reference EQ influence.", "hint", wrap=True)
        self.profile_combo = QComboBox()
        self.profile_combo.setToolTip("Starting point for the intent controls. Adjust sliders freely afterwards.")
        self.profile_save = QPushButton("Save As…")
        self.profile_save.setToolTip("Save the current settings as a custom profile")
        self.profile_delete = QPushButton("Delete")
        self.profile_desc = label("", "muted", wrap=True)
        lay.addWidget(group("Mastering Profile", self.profile_combo, hbox(self.profile_save, self.profile_delete, None),
                            self.profile_desc))
        self.sliders: dict[str, ParameterSlider] = {}
        intent_widgets = []
        for key in ("target_lufs", "true_peak_ceiling", "max_limiter_gr", "compression_strength",
                    "reference_influence", "tonal_character"):
            lo, hi, default, unit = SLIDER_RANGES[key]
            title, step, dec, tip = SLIDER_INFO[key]
            kwargs = {}
            if key == "tonal_character":
                kwargs = {"formatter": _character_fmt, "min_label": "Warmer", "max_label": "Brighter"}
            s = ParameterSlider(title, lo, hi, default, step, unit, tip, dec, **kwargs)
            self.sliders[key] = s
            intent_widgets.append(s)
        idx = intent_widgets.index(self.sliders["reference_influence"])
        intent_widgets.insert(idx + 1, self.ref_hint)
        lay.addWidget(group("Mastering Intent", *intent_widgets, spacing=4))
        self.opt_tonal = QCheckBox("Tonal EQ correction")
        self.opt_tonal.setToolTip("Broad EQ only when regions fall outside the tolerance corridor (max 1.5 dB).")
        self.opt_dyneq = QCheckBox("Dynamic EQ")
        self.opt_dyneq.setToolTip("Cuts frequency regions only at the moments they protrude.")
        self.opt_multiband = QCheckBox("Multiband dynamics")
        self.opt_multiband.setToolTip("Gentle control of the low or high band when its level varies much more than the mix.")
        self.opt_lfstereo = QCheckBox("Low-frequency stereo stabilization")
        self.opt_lfstereo.setToolTip("Narrows stereo content below 100 Hz only when it threatens mono compatibility.")
        self.opt_enh = QCheckBox("Harmonic enhancement")
        self.opt_enh.setToolTip("Never applied unless enabled here.")
        lo, hi, default, unit = SLIDER_RANGES["enhancement_amount"]
        title, step, dec, tip = SLIDER_INFO["enhancement_amount"]
        self.enh_slider = ParameterSlider(title, lo, hi, default, step, unit, tip, dec)
        self.opt_adaptive = QCheckBox("Adaptive revisions")
        self.opt_adaptive.setToolTip("After rendering, look for technical problems and try revised parameters. "
                                     "A revision is kept only if it measurably improves the result.")
        self.opt_candidates = QCheckBox("Generate three candidates")
        self.opt_candidates.setToolTip("Render Dynamic, Balanced and Dense candidates independently and compare them.")
        lay.addWidget(group("Processing Options", self.opt_tonal, self.opt_dyneq, self.opt_multiband,
                            self.opt_lfstereo, self.opt_enh, self.enh_slider, self.opt_adaptive, self.opt_candidates,
                            spacing=6))
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        scroll.setMinimumWidth(max(300, content.minimumSizeHint().width() + 18))
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return scroll

    def _build_center(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(8)
        self.view_label = label("Waveform", "heading")
        self.overlay_box = QCheckBox("Show original outline")
        self.overlay_box.setChecked(True)
        lay.addLayout(hbox(self.view_label, None, self.overlay_box))
        self.waveform = WaveformView()
        lay.addWidget(self.waveform, 6)
        self.transport = TransportBar(self.ctx.player, show_devices=True)
        lay.addWidget(self.transport)
        lay.addWidget(label("Spectrum (follows playback)", "heading"))
        self.spectrum = SpectrumView()
        lay.addWidget(self.spectrum, 3)
        lay.addWidget(label("Processing Chain", "heading"))
        self.chain = ChainView(compact=True)
        lay.addWidget(self.chain)
        w.setMinimumWidth(400)
        return w

    def _build_right(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(10)
        self.master_btn = QPushButton("Start Mastering")
        self.master_btn.setProperty("role", "primary-large")
        self.master_btn.setToolTip("Decide, render and verify in the background (Ctrl+Enter)")
        self.master_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setProperty("role", "danger")
        self.cancel_btn.setToolTip("Stop the running job (Esc). Previous results stay intact.")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        self.status_label = label("Import a mix to begin.", "muted", wrap=True)
        self.mode_label = label("", "muted", wrap=True)
        mastering_box = group("Mastering", self.master_btn, self.mode_label, hbox(self.progress, self.cancel_btn),
                              self.status_label)
        self.master_btn.setMinimumHeight(44)
        lay.addWidget(mastering_box)
        self.metrics = DataTable(["Measurement", "Original", "Master"], stretch_column=0)
        self.metrics.setMinimumHeight(250)
        lay.addWidget(group("Technical Analysis", self.metrics), 3)
        self.flags = QListWidget()
        self.flags.setWordWrap(True)
        self.flags.setMinimumHeight(120)
        lay.addWidget(group("Quality Flags", self.flags), 2)
        self.activity = QListWidget()
        self.activity.setWordWrap(True)
        self.activity.setMinimumHeight(120)
        lay.addWidget(group("Activity", self.activity), 2)
        notice = label("Technical checks are not a substitute for listening. Compare the original and master at "
                       "matched loudness before approving a release.", "notice", wrap=True)
        lay.addWidget(notice)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(w)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(290)
        return scroll

    # ------------------------------------------------------------------ wiring
    def _connect(self) -> None:
        c = self.ctx
        self.import_btn.clicked.connect(self.choose_source)
        self.ref_btn.clicked.connect(self.choose_reference)
        self.ref_clear.clicked.connect(self.clear_reference)
        self.master_btn.clicked.connect(self.start_mastering)
        self.cancel_btn.clicked.connect(c.runner.cancel)
        self.profile_combo.activated.connect(lambda i: self.apply_profile(self.profile_combo.itemText(i)))
        self.profile_save.clicked.connect(self.save_profile)
        self.profile_delete.clicked.connect(self.delete_profile)
        for s in self.sliders.values():
            s.valueChanged.connect(self._settings_changed)
        self.enh_slider.valueChanged.connect(self._settings_changed)
        for box in (self.opt_tonal, self.opt_dyneq, self.opt_multiband, self.opt_lfstereo, self.opt_enh,
                    self.opt_adaptive, self.opt_candidates):
            box.toggled.connect(self._settings_changed)
        self.waveform.seek_requested.connect(c.player.seek)
        self.waveform.import_requested.connect(self.choose_source)
        c.player.position_changed.connect(self.waveform.set_position)
        c.player.source_changed.connect(self._on_audible_source)
        self.overlay_box.toggled.connect(lambda _: self._on_audible_source(c.player.engine.active or ""))
        self.transport.device_selected.connect(self._device_selected)
        self.chain.group_clicked.connect(lambda g: (c.show_group.emit(g), c.navigate.emit("Processing Details")))
        c.runner.started.connect(lambda _n: self.update_state())
        c.runner.idle.connect(self.update_state)
        c.runner.progress.connect(self._on_progress)
        c.runner.finished.connect(self._on_job_finished)
        c.runner.failed.connect(self._on_job_failed)
        c.runner.cancelled.connect(self._on_job_cancelled)
        c.log.connect(self._log)
        c.results_changed.connect(self.refresh_results)
        c.selection_changed.connect(lambda _l: self.refresh_results())
        c.theme.changed.connect(self._on_theme)
        self._refresh_profiles()

    def _on_theme(self) -> None:
        self.update_state()

    def _device_selected(self, name: str) -> None:
        if self.ctx.player.set_device(name):
            self.ctx.prefs.audio_device = name
            self.ctx.save_prefs()
            self._log("info", f"Audio output: {name}")

    # ------------------------------------------------------------------ settings
    def load_settings(self, s: MasteringSettings) -> None:
        self._loading_settings = True
        for key, slider in self.sliders.items():
            slider.setValue(getattr(s, key))
        self.enh_slider.setValue(s.enhancement_amount)
        self.opt_tonal.setChecked(s.tonal_correction)
        self.opt_dyneq.setChecked(s.dynamic_eq)
        self.opt_multiband.setChecked(s.multiband)
        self.opt_lfstereo.setChecked(s.lf_stereo)
        self.opt_enh.setChecked(s.harmonic_enhancement)
        self.opt_adaptive.setChecked(s.adaptive_revisions)
        self.opt_candidates.setChecked(s.generate_candidates)
        idx = self.profile_combo.findText(s.profile)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)
        self.profile_desc.setText(PROFILE_DESCRIPTIONS.get(s.profile, "Custom profile."))
        self._loading_settings = False
        self.enh_slider.setEnabled(s.harmonic_enhancement)

    def current_settings(self) -> MasteringSettings:
        s = MasteringSettings()
        for key, slider in self.sliders.items():
            setattr(s, key, slider.value())
        s.enhancement_amount = self.enh_slider.value()
        s.tonal_correction = self.opt_tonal.isChecked()
        s.dynamic_eq = self.opt_dyneq.isChecked()
        s.multiband = self.opt_multiband.isChecked()
        s.lf_stereo = self.opt_lfstereo.isChecked()
        s.harmonic_enhancement = self.opt_enh.isChecked()
        s.adaptive_revisions = self.opt_adaptive.isChecked()
        s.generate_candidates = self.opt_candidates.isChecked()
        s.profile = self.profile_combo.currentText() or "Balanced"
        return s

    def _settings_changed(self, *_):
        if self._loading_settings:
            return
        self.enh_slider.setEnabled(self.opt_enh.isChecked())
        self.ctx.prefs.mastering = self.current_settings().to_dict()
        self.ctx.save_prefs()
        self.update_state()

    def _refresh_profiles(self) -> None:
        current = self.profile_combo.currentText()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItems(self.ctx.profiles.names())
        idx = self.profile_combo.findText(current or self.ctx.prefs.mastering.get("profile", "Balanced"))
        self.profile_combo.setCurrentIndex(max(0, idx))
        self.profile_combo.blockSignals(False)
        self.profile_delete.setEnabled(not self.ctx.profiles.is_builtin(self.profile_combo.currentText()))

    def apply_profile(self, name: str) -> None:
        base = self.current_settings()
        s = self.ctx.profiles.get(name, base)
        if name in PROFILES:
            for keep in ("tonal_character", "reference_influence", "tonal_correction", "dynamic_eq", "multiband",
                         "lf_stereo", "harmonic_enhancement", "enhancement_amount", "adaptive_revisions",
                         "generate_candidates"):
                setattr(s, keep, getattr(base, keep))
        self.load_settings(s)
        self.profile_delete.setEnabled(not self.ctx.profiles.is_builtin(name))
        self._settings_changed()
        self._log("info", f"Profile '{name}' loaded.")

    def save_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Profile", "Profile name:")
        if not ok or not name.strip():
            return
        try:
            self.ctx.profiles.save(name, self.current_settings())
        except ValueError as exc:
            QMessageBox.warning(self, "Save Profile", str(exc))
            return
        self._refresh_profiles()
        self.profile_combo.setCurrentText(name.strip())
        self.profile_desc.setText("Custom profile.")
        self._settings_changed()
        self._log("info", f"Profile '{name.strip()}' saved.")

    def delete_profile(self) -> None:
        name = self.profile_combo.currentText()
        if self.ctx.profiles.is_builtin(name):
            return
        if QMessageBox.question(self, "Delete Profile", f"Delete the custom profile '{name}'?") == QMessageBox.Yes:
            self.ctx.profiles.delete(name)
            self._refresh_profiles()
            self.apply_profile("Balanced")

    # ------------------------------------------------------------------ import
    def choose_source(self) -> None:
        start = self.ctx.prefs.last_import_directory or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Import Mix", start, AUDIO_FILTER)
        if path:
            self.import_source(path)

    def import_source(self, path: str) -> bool:
        if self.ctx.runner.busy:
            self._log("warning", "Wait for the current job to finish or cancel it.")
            return False
        self.ctx.prefs.last_import_directory = str(Path(path).parent)
        self.ctx.save_prefs()
        self.ctx.player.stop()
        self._log("info", f"Importing {Path(path).name}")
        return self.ctx.runner.start("import", lambda progress: self.ctx.session.load_source(path, progress))

    def choose_reference(self) -> None:
        start = self.ctx.prefs.last_import_directory or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Import Reference", start, AUDIO_FILTER)
        if path:
            self.import_reference(path)

    def import_reference(self, path: str) -> bool:
        if self.ctx.runner.busy:
            return False
        self._log("info", f"Importing reference {Path(path).name}")
        return self.ctx.runner.start("reference", lambda progress: self.ctx.session.load_reference(path, progress))

    def clear_reference(self) -> None:
        self.ctx.session.clear_reference()
        self.ctx.reference_changed.emit()
        self.update_state()

    # ------------------------------------------------------------------ mastering
    def start_mastering(self) -> bool:
        if self.ctx.session.source is None or self.ctx.runner.busy:
            return False
        settings = self.current_settings()
        self.ctx.prefs.mastering = settings.to_dict()
        self.ctx.save_prefs()
        mode = "three candidates" if settings.generate_candidates else "a single master"
        self._log("info", f"Mastering {mode}: target {settings.target_lufs:.1f} LUFS, ceiling "
                          f"{settings.true_peak_ceiling:.1f} dBTP, adaptive revisions "
                          f"{'on' if settings.adaptive_revisions else 'off'}.")
        return self.ctx.runner.start("master", lambda progress: self.ctx.session.run_mastering(settings, progress))

    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(fraction * 1000))
        if message:
            self.status_label.setText(message)

    def _on_job_finished(self, name: str, result) -> None:
        s = self.ctx.session
        if name == "import":
            self.analyzer = SpectrumAnalyzer(s.source.sample_rate)
            self.waveform.clear()
            self.waveform.set_source("Original", s.source.samples, s.source.sample_rate)
            self.waveform.set_markers([(p.start, p.label()) for p in s.passages[1:]])
            self.ctx.refresh_player_sources()
            self.status_label.setText("Analysis complete. Choose settings and press Master.")
            a = s.analysis
            self._log("info", f"Analysed {s.source.name}: {a.integrated_lufs:.1f} LUFS, {a.true_peak_dbtp:.2f} dBTP, "
                              f"LRA {a.loudness_range_lu:.1f} LU, {len(s.passages)} passages.")
            self.ctx.source_loaded.emit()
            self.ctx.results_changed.emit()
        elif name == "reference":
            self._log("info", f"Reference loaded: {s.reference.name}")
            self.ctx.reference_changed.emit()
        elif name == "master":
            rec = s.recommendation or {}
            self._log("info", f"Mastering complete. Recommended: {rec.get('recommended')}.")
            for label_, r in s.results.items():
                for rev in r.revisions:
                    self._log("info", f"{label_} revision {rev.attempt}: {rev.problem} -> "
                                      f"{'accepted' if rev.accepted else 'rejected'}")
            keep = {"Original", *s.results.keys()}
            self.waveform.remove_sources(keep)
            for label_, r in s.results.items():
                self.waveform.set_source(label_, r.audio, r.sample_rate)
            self.ctx.refresh_player_sources()
            self.ctx.player.select_source(s.selected_label)
            self.status_label.setText("Mastering complete. Compare the candidates, then approve the final master."
                                      if len(s.results) > 1 else
                                      "Mastering complete. Listen against the original, then export.")
            self.ctx.results_changed.emit()
            self.ctx.approval_changed.emit()
        self.progress.setValue(1000)
        self.update_state()

    def _on_job_failed(self, name: str, message: str, tb: str) -> None:
        if name not in ("import", "reference", "master"):
            return
        self.progress.setValue(0)
        what = {"import": "Import", "reference": "Reference import", "master": "Mastering"}[name]
        self.status_label.setText(f"{what} failed: {message}")
        self._log("error", f"{what} failed: {message}")
        if name == "master" and self.ctx.session.results:
            self._log("info", "The previous successful master is unchanged.")
        QMessageBox.warning(self, what, f"{what} failed:\n\n{message}")
        self.update_state()

    def _on_job_cancelled(self, name: str) -> None:
        if name not in ("import", "reference", "master"):
            return
        self.progress.setValue(0)
        self.status_label.setText("Cancelled. Previous results are unchanged.")
        self._log("warning", f"{name.capitalize()} cancelled; previous results kept.")
        self.update_state()

    # ------------------------------------------------------------------ display
    def _on_audible_source(self, key: str) -> None:
        overlay = "Original" if self.overlay_box.isChecked() and key != "Original" else None
        self.waveform.show_source(key or "Original", overlay)
        self.view_label.setText(f"Waveform - {key or 'Original'}")

    def _update_spectrum(self) -> None:
        player = self.ctx.player
        if not player.has_audio or not self.isVisible():
            return
        if not player.engine.playing and getattr(self, "_last_static_pos", None) == (player.engine.position, player.engine.active):
            return
        block = player.engine.audible_block(self.analyzer.fft_size, player.device.latency_frames() if player.engine.playing else 0)
        if block is None:
            return
        smooth = 0.55 if self.ctx.theme.animations else 1.0
        levels, peaks = self.analyzer.update(block, 0.033, smooth)
        if not self.ctx.theme.animations:
            peaks = levels
        self.spectrum.set_data(levels, peaks, self.analyzer.centres, player.engine.active or "")
        if not player.engine.playing:
            self._last_static_pos = (player.engine.position, player.engine.active)

    def refresh_results(self) -> None:
        s = self.ctx.session
        a = s.analysis
        rows = []
        r = s.selected_result()
        if a is not None:
            m = r.analysis if r else None
            for title, key, unit in (("Integrated loudness", "integrated_lufs", "LUFS"),
                                     ("Loudness range", "loudness_range_lu", "LU"),
                                     ("Max short-term", "max_short_term_lufs", "LUFS"),
                                     ("True peak", "true_peak_dbtp", "dBTP"),
                                     ("Sample peak", "sample_peak_dbfs", "dBFS"),
                                     ("RMS", "rms_dbfs", "dBFS"),
                                     ("Crest factor", "crest_factor_db", "dB"),
                                     ("PLR", "peak_to_loudness_ratio", "dB"),
                                     ("Stereo correlation", "correlation", ""),
                                     ("LF correlation", "lf_correlation", ""),
                                     ("Side / mid", "side_to_mid_db", "dB"),
                                     ("DC offset", "dc_offset_dbfs", "dBFS"),
                                     ("Transients", "transient_density_per_s", "/s")):
                ov = getattr(a, key)
                mv = getattr(m, key) if m else None
                rows.append([f"{title} ({unit})" if unit else title, round(ov, 2), round(mv, 2) if mv is not None else None])
        self.metrics.set_rows(rows)
        self.flags.clear()
        if a is None:
            QListWidgetItem("Flags appear after a mix is imported.", self.flags)
        else:
            for f in a.flags:
                QListWidgetItem(severity_icon(f["level"]), f["message"], self.flags)
            if not a.flags:
                QListWidgetItem(severity_icon("ok"), "No technical issues detected in the original.", self.flags)
        if r is not None:
            for w in r.warnings[:20]:
                QListWidgetItem(severity_icon("warning"), f"{r.label}: {w}", self.flags)
            self.chain.set_stages(r.stages)
        else:
            self.chain.set_stages([])
        self.update_state()

    def update_state(self) -> None:
        s = self.ctx.session
        busy = self.ctx.runner.busy
        self.master_btn.setEnabled(s.source is not None and not busy)
        if s.source is None:
            self.mode_label.setText("Import a mix to enable mastering (Ctrl+O, or drop a file on the window).")
        elif busy:
            self.mode_label.setText("Working in the background. You can keep listening and browsing.")
        else:
            cand = self.opt_candidates.isChecked()
            adaptive = self.opt_adaptive.isChecked()
            self.mode_label.setText(("Renders Dynamic, Balanced and Dense candidates" if cand else "Renders one master")
                                    + (" with adaptive revisions." if adaptive else " (fixed processing)."))
        self.ref_hint.setVisible(s.reference is None)
        self.cancel_btn.setEnabled(busy)
        self.cancel_btn.setVisible(busy)
        self.progress.setVisible(busy or self.progress.value() > 0)
        self.import_btn.setEnabled(not busy)
        self.ref_btn.setEnabled(not busy)
        self.ref_clear.setEnabled(s.reference is not None and not busy)
        self.sliders["reference_influence"].setEnabled(s.reference is not None)
        if s.source is not None:
            info = s.source
            self.source_label.setText(f"<b>{info.path.name}</b><br>{format_time(info.duration, True)} · "
                                      f"{info.sample_rate} Hz · {'Mono' if info.source_channels == 1 else 'Stereo'} · "
                                      f"{info.source_format} {info.source_subtype}")
        if s.reference_audio is not None:
            ra = s.reference_audio
            self.ref_label.setText(f"<b>{ra.path.name}</b><br>{format_time(ra.duration, True)} · "
                                   f"{s.reference.analysis.integrated_lufs:.1f} LUFS")
        else:
            self.ref_label.setText("No reference loaded (optional).")

    def _log(self, level: str, message: str) -> None:
        item = QListWidgetItem(severity_icon(level), message)
        self.activity.addItem(item)
        self.activity.scrollToBottom()
        if self.activity.count() > 300:
            self.activity.takeItem(0)
