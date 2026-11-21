#!/usr/bin/env python3
"""Regenerate tests/regression/baseline.json.

Run ONLY when an audio-engine change is intentional. GUI or packaging changes
must leave the baseline untouched (tests/test_regression.py enforces this).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from regression_case import render_case  # noqa: E402


def main() -> int:
    data = render_case()
    out = ROOT / "tests" / "regression" / "baseline.json"
    out.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Baseline written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
