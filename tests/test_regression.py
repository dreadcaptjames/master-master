"""Default mastering output must not change unless the audio engine is changed intentionally.

If this fails after a GUI/packaging-only change, the change altered audio processing and must be reverted.
If the audio engine was deliberately changed, regenerate with scripts/update_regression_baseline.py and
document the change.
"""

import json
import platform
from pathlib import Path

import pytest

from regression_case import render_case

BASELINE = Path(__file__).resolve().parent / "regression" / "baseline.json"


@pytest.mark.slow
def test_default_mastering_output_unchanged():
    if not BASELINE.exists():
        pytest.skip("No regression baseline recorded (run scripts/update_regression_baseline.py)")
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    now = render_case()
    for name, expected in base["cases"].items():
        got = now["cases"][name]
        assert got["stages"] == expected["stages"], name
        for key, value in expected["metrics"].items():
            assert got["metrics"][key] == pytest.approx(value, abs=0.02), (name, key)
        if base["platform"] == f"{platform.system()}-{platform.machine()}":
            # identical platform: the quantised output should be bit-identical
            assert got["sha256_q20"] == expected["sha256_q20"], name
