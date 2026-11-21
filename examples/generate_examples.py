#!/usr/bin/env python3
"""Regenerate the example recordings in this folder.

* example_mix.flac        - synthetic unmastered mix (quiet, loud, dense and transient-heavy passages)
* example_reference.flac  - brighter, denser synthetic "reference" for reference-EQ experiments

Both are generated deterministically; no third-party audio is included.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from audio_mastering import testsignals  # noqa: E402
from audio_mastering.filters import apply_sos, high_shelf  # noqa: E402


def main() -> int:
    sr = 44100
    mix = testsignals.generate_programme(sr, section_seconds=8.0, seed=2024)
    sf.write(HERE / "example_mix.flac", mix, sr, subtype="PCM_24")
    ref = testsignals.generate_programme(sr, section_seconds=5.0, seed=99).astype(np.float64)
    ref = apply_sos(high_shelf(6000, 3.0, sr), ref)
    ref = np.tanh(ref * 3.0) / 3.0
    ref *= 10 ** (-1.0 / 20) / np.max(np.abs(ref))
    sf.write(HERE / "example_reference.flac", ref.astype(np.float32), sr, subtype="PCM_24")
    print("Examples written to", HERE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
