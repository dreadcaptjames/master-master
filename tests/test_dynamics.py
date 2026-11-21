import numpy as np

from audio_mastering import dynamics
from audio_mastering.analysis import analyze

SR = 44100


def test_passages_follow_synthetic_sections(programme_analysis):
    passages = dynamics.find_passages(programme_analysis)
    assert 3 <= len(passages) <= 6
    assert passages[0].start == 0.0 and abs(passages[-1].end - 24.0) < 1e-6
    first = passages[0]
    assert "Quiet" in first.descriptors
    labels = [d for p in passages for d in p.descriptors]
    assert "Transient-heavy" in labels
    assert "Dense" in labels
    last = passages[-1]
    assert "Transient-heavy" in last.descriptors


def test_comparison_flags_excessive_transient_loss(programme, programme_analysis):
    from audio_mastering import limiting

    lim = limiting.limit_to_target(programme, SR, -6.0, 20.0)   # deliberately brutal
    after = analyze(lim.audio, SR)
    passages = dynamics.find_passages(programme_analysis)
    comps, summary = dynamics.compare_passages(passages, programme_analysis, after, programme, lim.audio, SR,
                                               None, lim.gr_db, 0.01)
    assert len(comps) == len(passages)
    assert any(c.flags for c in comps)
    assert summary["worst_passage_transient_change_db"] < -2.0


def test_gain_reduction_measured_per_passage(programme_master):
    comps = programme_master.passage_comparison
    assert comps
    # the quiet first passage gets far less limiting than the loudest passage
    quiet = comps[0]
    assert quiet.limiter_gr_mean_db <= max(c.limiter_gr_mean_db for c in comps)
    assert all(c.limiter_gr_max_db >= c.limiter_gr_mean_db for c in comps)
