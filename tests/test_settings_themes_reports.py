import json

import pytest

from audio_mastering import themes
from audio_mastering.engine import MasteringSettings
from audio_mastering.settings import Preferences, ProfileStore, load_preferences, save_preferences


def test_preferences_roundtrip_and_sanitising(tmp_path):
    p = Preferences(theme="Graphite", text_scale=120, density="compact", export_formats=["mp3", "bogus"],
                    output_directory="/x", audio_device="USB")
    p.mastering = MasteringSettings(target_lufs=-11.5, tonal_character=40).to_dict()
    save_preferences(p, tmp_path)
    q = load_preferences(tmp_path)
    assert q.theme == "Graphite" and q.text_scale == 120 and q.density == "compact"
    assert q.export_formats == ["mp3"]
    assert q.mastering_settings().target_lufs == -11.5 and q.mastering_settings().tonal_character == 40
    (tmp_path / "preferences.json").write_text(json.dumps({"text_scale": 999, "density": "x", "splitter_states": 3}),
                                              encoding="utf-8")
    r = load_preferences(tmp_path)
    assert r.text_scale == 150 and r.density == "comfortable" and r.splitter_states == {}
    (tmp_path / "preferences.json").write_text("{corrupt", encoding="utf-8")
    assert load_preferences(tmp_path).theme == "Dark Navy"


def test_profile_store(tmp_path):
    store = ProfileStore(tmp_path)
    assert store.names()[:3] == ["Dynamic", "Balanced", "Loud"]
    with pytest.raises(ValueError):
        store.save("Loud", MasteringSettings())
    store.save("My Rock", MasteringSettings(target_lufs=-9.5))
    again = ProfileStore(tmp_path)
    assert "My Rock" in again.names()
    assert again.get("My Rock").target_lufs == -9.5
    again.delete("My Rock")
    assert "My Rock" not in ProfileStore(tmp_path).names()


def test_five_complete_themes():
    available = themes.available_themes()
    assert list(available) == ["Dark Navy", "Graphite", "Dark Red", "Light", "High Contrast"]
    for t in available.values():
        assert all(k in t.tokens for k in themes.REQUIRED_TOKENS)
        css = themes.build_stylesheet(t, 110, "compact")
        for widget in ("QPushButton", "QSlider", "QProgressBar", "QTableWidget", "QToolTip", "QGroupBox"):
            assert widget in css
        assert t.tokens["window_bg"] in css


def test_theme_overrides():
    t = themes.available_themes()["Graphite"].with_overrides(accent="#ff0000", waveform="#00ff00", contrast="increased")
    assert t.color("accent") == "#ff0000" and t.color("slider_fill") == "#ff0000"
    assert t.color("waveform_left") == "#00ff00"
    assert t.color("text_muted") == t.tokens["text"]
    assert themes.is_valid_color("#abcdef") and not themes.is_valid_color("red")


def test_reports_written_to_workspace_only(tmp_path, wav_file):
    from audio_mastering.session import MasteringSession

    s = MasteringSession(workspace=tmp_path / "ws")
    s.load_source(wav_file)
    s.run_mastering(MasteringSettings(generate_candidates=False, adaptive_revisions=False))
    s.approve()
    dest = tmp_path / "Masters"
    dest.mkdir()
    out = s.export(dest, ["wav24"])
    assert out.status == "published"
    assert [p.name for p in dest.iterdir()] == ["Song_MASTER.wav"]
    j, h = s.last_report
    assert str(tmp_path / "ws") in str(j) and j.exists() and h.exists()
    report = json.loads(j.read_text(encoding="utf-8"))
    for key in ("source", "original_analysis", "settings", "candidates", "passages", "listening_approval",
                "render_history", "exports", "final_master", "notice"):
        assert key in report
    assert report["listening_approval"]["approved"] is True
    assert report["source"]["sample_rate"] == 44100
    assert report["final_master"]["before_after"]
    assert report["candidates"][0]["gain_reduction_history"]["limiter_db"]
    html = h.read_text(encoding="utf-8")
    assert "Technical validation confirms measurable properties only" in html


def test_single_master_exports_without_approval(tmp_path, wav_file):
    from audio_mastering.session import MasteringSession

    s = MasteringSession(workspace=tmp_path / "ws")
    s.load_source(wav_file)
    assert s.export_label is None
    s.run_mastering(MasteringSettings(generate_candidates=False, adaptive_revisions=False))
    assert s.single_master and not s.requires_approval
    assert s.approved_label is None and s.export_label == "Master"
    dest = tmp_path / "out"
    dest.mkdir()
    out = s.export(dest, ["wav24"])
    assert out.status == "published"
    report = json.loads(s.last_report[0].read_text(encoding="utf-8"))
    assert report["listening_approval"]["required"] is False
    assert report["listening_approval"]["export_master"] == "Master"


def test_candidates_require_approval_before_export(tmp_path, wav_file):
    from audio_mastering.session import MasteringSession

    s = MasteringSession(workspace=tmp_path / "ws")
    s.load_source(wav_file)
    s.run_mastering(MasteringSettings(generate_candidates=True, adaptive_revisions=False))
    assert len(s.results) == 3 and s.requires_approval and s.export_label is None
    with pytest.raises(RuntimeError, match="approve"):
        s.export(tmp_path, ["wav24"])
    label = s.approve("B: Balanced")
    assert s.export_label == label
    s.select("C: Dense")                       # changing the selection withdraws the approval
    assert s.approved_label is None and s.export_label is None


def test_failed_render_keeps_previous_results(tmp_path, wav_file, monkeypatch):
    from audio_mastering import session as session_mod
    from audio_mastering.jobs import CancelledError

    s = session_mod.MasteringSession(workspace=tmp_path / "ws")
    s.load_source(wav_file)
    first = s.run_mastering(MasteringSettings(generate_candidates=False, adaptive_revisions=False))

    def boom(*a, **k):
        raise CancelledError("cancelled")

    monkeypatch.setattr(session_mod.adaptive, "master_adaptive", boom)
    with pytest.raises(CancelledError):
        s.run_mastering(MasteringSettings(generate_candidates=True))
    assert s.results == first
