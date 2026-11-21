import numpy as np
import pytest

from audio_mastering import adaptive, candidates
from audio_mastering.engine import MasteringSettings, StageCache, master

SR = 44100


@pytest.fixture(scope="module")
def three(programme, programme_analysis):
    user = MasteringSettings(adaptive_revisions=False)
    cache = StageCache()
    out = []
    for d in candidates.CANDIDATES:
        r = master(programme, SR, d.derive(user), programme_analysis, label=candidates.candidate_label(d), cache=cache)
        r.score = candidates.score(r, user)
        out.append(r)
    return user, out


def test_candidates_have_distinct_objectives(three):
    user, (a, b, c) = three
    assert a.metrics["integrated_lufs"] < b.metrics["integrated_lufs"] < c.metrics["integrated_lufs"]
    assert a.metrics["limiter_gr_p995_db"] <= c.metrics["limiter_gr_p995_db"]
    assert a.settings.compression_strength < b.settings.compression_strength < c.settings.compression_strength
    for r in (a, b, c):
        assert r.metrics["true_peak_dbtp"] <= user.true_peak_ceiling + 0.05
        assert not np.shares_memory(r.audio, a.audio) or r is a


def test_scores_are_transparent(three):
    user, results = three
    for r in results:
        s = r.score
        assert 0 <= s["total"] <= 100
        assert set(s["components"]) >= {"loudness", "transients", "dynamics", "limiter", "tonal", "stereo"}
        assert abs(sum(s["weights"].values()) - 1.0) < 1e-6
        assert "not a measure of perceived" in s["disclaimer"]
    rec = candidates.recommend(results, user)
    assert rec["recommended"] in {r.label for r in results}
    assert len(rec["tradeoffs"]) == 2
    rows = candidates.comparison_table(results)
    assert any(row["metric"] == "Technical score" for row in rows)


def test_hard_requirement_failure_makes_candidate_ineligible(three):
    user, results = three
    strict = user.copy(true_peak_ceiling=-3.0)
    s = candidates.score(results[2], strict)
    assert not s["eligible"] and s["hard_failures"]
    rec = candidates.recommend([results[2]], strict)
    assert rec["recommended"] is None


def test_adaptive_disabled_equals_fixed_processing(programme, programme_analysis):
    s = MasteringSettings(adaptive_revisions=False)
    fixed = master(programme, SR, s, programme_analysis)
    r = adaptive.master_adaptive(programme, SR, s, programme_analysis, None, "Master", s)
    assert r.revisions == []
    assert np.array_equal(r.audio, fixed.audio)


def test_adaptive_revision_records_and_changes_parameters(programme, programme_analysis):
    s = MasteringSettings(target_lufs=-9.0, max_limiter_gr=8.0, compression_strength=90.0, adaptive_revisions=True)
    r = adaptive.master_adaptive(programme, SR, s, programme_analysis, None, "Master", s, cache=StageCache())
    assert r.revisions, "a heavy setting should trigger at least one revision attempt"
    for rec in r.revisions:
        assert rec.problem and rec.parameter and rec.explanation
        assert rec.previous_value != rec.revised_value
        assert set(rec.measurements_before) == set(adaptive.TRACKED)
        assert isinstance(rec.accepted, bool)
    if any(rec.accepted for rec in r.revisions):
        assert r.settings.to_dict() != s.to_dict()


def test_rejected_revision_keeps_original(monkeypatch, programme, programme_analysis):
    s = MasteringSettings(target_lufs=-9.0, max_limiter_gr=8.0, compression_strength=90.0, adaptive_revisions=True)
    original_score = candidates.score
    calls = {"n": 0}

    def fake_score(result, user):
        calls["n"] += 1
        out = original_score(result, user)
        out["total"] = 80.0 if calls["n"] == 1 else 10.0   # every revision looks worse
        return out

    monkeypatch.setattr(candidates, "score", fake_score)
    r = adaptive.master_adaptive(programme, SR, s, programme_analysis, None, "Master", s, cache=StageCache())
    assert r.revisions and not any(rec.accepted for rec in r.revisions)
    assert r.settings.target_lufs == s.target_lufs
    assert r.settings.compression_strength == s.compression_strength
    assert all("Rejected" in rec.explanation for rec in r.revisions)
