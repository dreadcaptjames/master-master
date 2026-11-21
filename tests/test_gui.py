"""GUI initialisation and workflow tests (offscreen Qt). Skipped if Qt cannot start."""

import os

import pytest

pytestmark = pytest.mark.gui


@pytest.fixture()
def window(qapp, tmp_path, monkeypatch):
    from audio_mastering.gui.app import build_window

    w, ctx = build_window(open_audio_device=False)
    w.resize(1440, 900)
    w.show()
    qapp.processEvents()
    yield w, ctx
    ctx.runner.cancel()
    ctx.runner.wait(30000)
    w.close()
    qapp.processEvents()


def test_window_has_all_workspaces(window):
    w, ctx = window
    assert list(w.pages) == ["Mastering", "Analysis", "Candidate Comparison", "Export", "Processing Details",
                             "Appearance"]
    assert not w.windowIcon().isNull()
    for name in w.pages:
        w.show_workspace(name)
        assert w.stack.currentWidget() is w.pages[name]


def test_sliders_have_required_parts(window):
    w, ctx = window
    page = w.pages["Mastering"]
    expected = {"target_lufs", "true_peak_ceiling", "max_limiter_gr", "compression_strength", "reference_influence",
                "tonal_character"}
    assert set(page.sliders) == expected
    for key, s in page.sliders.items():
        assert s.name_label.text() and s.value_label.text()
        assert s.min_label.text() and s.max_label.text()
        assert s.toolTip()
        s.setValue(s.maximum)
        assert s.reset_button.isEnabledTo(s)
        s.reset()
        assert abs(s.value() - s.default) < 1e-9
    tc = page.sliders["tonal_character"]
    assert tc.value_label.text() == "Neutral"
    assert tc.min_label.text() == "Warmer" and tc.max_label.text() == "Brighter"
    tc.setValue(50)
    assert page.current_settings().tonal_character == 50


def test_profiles_apply_to_sliders(window):
    w, ctx = window
    page = w.pages["Mastering"]
    page.apply_profile("Loud")
    assert page.sliders["target_lufs"].value() == -10.0
    page.apply_profile("Dynamic")
    assert page.sliders["target_lufs"].value() == -15.0


def test_theme_switching_is_immediate(window, qapp):
    w, ctx = window
    seen = []
    ctx.theme.changed.connect(lambda: seen.append(ctx.theme.theme.name))
    for name in ["Graphite", "Dark Red", "Light", "High Contrast", "Dark Navy"]:
        ctx.prefs.theme = name
        ctx.theme.apply(ctx.prefs)
        qapp.processEvents()
        assert ctx.theme.theme.name == name
        assert ctx.theme.theme.tokens["window_bg"] in qapp.styleSheet()
    assert seen[-1] == "Dark Navy"


@pytest.mark.parametrize("width,height", [(1366, 768), (1440, 900), (1920, 1080)])
def test_columns_visible_at_common_resolutions(qapp, width, height):
    from PySide6.QtWidgets import QSplitter

    from audio_mastering.gui.app import build_window

    w, ctx = build_window(open_audio_device=False)
    w.resize(width, height)
    w.show()
    qapp.processEvents()
    for name, page in w.pages.items():
        w.show_workspace(name)
        qapp.processEvents()
        for sp in page.findChildren(QSplitter):
            sizes = sp.sizes()
            assert all(s >= 150 for s in sizes), (name, width, sizes)
    w.close()


def test_full_workflow_import_master_approve_export(window, qapp, wav_file, tmp_path):
    w, ctx = window
    page = w.pages["Mastering"]
    assert page.import_source(str(wav_file))
    ctx.runner.wait(120000)
    qapp.processEvents()
    assert ctx.session.analysis is not None
    assert ctx.player.has_audio
    page.opt_candidates.setChecked(False)
    page.opt_adaptive.setChecked(False)
    assert page.start_mastering()
    assert page.cancel_btn.isEnabled()
    ctx.runner.wait(300000)
    qapp.processEvents()
    assert list(ctx.session.results) == ["Master"]
    assert page.chain.stages
    cands = w.pages["Candidate Comparison"]
    assert not cands.approve_btn.isEnabled()          # listening confirmation required
    cands.listened.setChecked(True)
    assert cands.approve_btn.isEnabled()
    cands.approve_btn.click()
    assert ctx.session.approved_label == "Master"
    exp = w.pages["Export"]
    dest = tmp_path / "Masters"
    dest.mkdir()
    exp.dest_edit.setText(str(dest))
    for key, box in exp.format_boxes.items():
        box.setChecked(key == "wav24")
    exp.update_state()
    assert exp.export_btn.isEnabled()
    assert exp.start_export()
    ctx.runner.wait(120000)
    qapp.processEvents()
    assert [p.name for p in dest.iterdir()] == ["Song_MASTER.wav"]
    assert exp.results.topLevelItemCount() == 1
    details = w.pages["Processing Details"]
    details.refresh()
    assert details.tree.topLevelItemCount() == 8


def test_cancel_mastering_keeps_state(window, qapp, wav_file):
    w, ctx = window
    page = w.pages["Mastering"]
    page.import_source(str(wav_file))
    ctx.runner.wait(120000)
    page.opt_candidates.setChecked(True)
    page.start_mastering()
    ctx.runner.cancel()
    ctx.runner.wait(120000)
    qapp.processEvents()
    assert ctx.session.results == {}
    assert page.master_btn.isEnabled()


def test_player_controller_ab(qapp):
    import numpy as np

    from audio_mastering.gui.player import PlayerController

    pc = PlayerController(open_device=False)
    x = np.zeros((48000, 2), dtype=np.float32)
    pc.set_sources(x, 48000, {"Master": x}, {"Original": -20.0, "Master": -14.0}, "Master")
    pc.select_source("Original")
    pc.play()
    pc.engine.render(4800)
    pc.show_original(False)
    assert pc.engine.active == "Master" and pc.engine.position == 4800
    pc.seek(0.5)
    assert abs(pc.engine.position_seconds - 0.5) < 1e-6
    pc.shutdown()
