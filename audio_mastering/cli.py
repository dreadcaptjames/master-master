"""Command-line mastering (headless) using the same engine as the GUI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import PROFILES, MasteringSettings, settings_for_profile
from .export import FORMATS
from .jobs import Progress


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="audio_mastering master", description="Master a mix without the GUI.")
    p.add_argument("input")
    p.add_argument("--out", required=True, help="destination folder for final masters")
    p.add_argument("--profile", choices=list(PROFILES), default="Balanced")
    p.add_argument("--target", type=float, help="target integrated loudness (LUFS)")
    p.add_argument("--ceiling", type=float, help="true-peak ceiling (dBTP)")
    p.add_argument("--formats", default="wav24", help=f"comma separated: {','.join(FORMATS)}")
    p.add_argument("--reference", help="optional reference track")
    p.add_argument("--candidates", action="store_true", help="render three candidates and export the recommended one")
    p.add_argument("--no-adaptive", action="store_true")
    p.add_argument("--overwrite", choices=["suffix", "replace", "cancel"], default="suffix")
    return p


def master_command(argv: list[str]) -> int:
    from .session import MasteringSession

    args = build_parser().parse_args(argv)
    settings: MasteringSettings = settings_for_profile(args.profile)
    if args.target is not None:
        settings.target_lufs = args.target
    if args.ceiling is not None:
        settings.true_peak_ceiling = args.ceiling
    settings.generate_candidates = args.candidates
    settings.adaptive_revisions = not args.no_adaptive

    def show(fraction: float, message: str) -> None:
        sys.stderr.write(f"\r[{fraction * 100:5.1f}%] {message[:70]:<70}")
        sys.stderr.flush()

    progress = Progress(show)
    session = MasteringSession()
    session.load_source(args.input, progress.sub(0, 0.15))
    if args.reference:
        session.load_reference(args.reference, progress.sub(0.15, 0.2))
    session.run_mastering(settings, progress.sub(0.2, 0.85))
    label = session.approve(session.selected_label)
    sys.stderr.write("\n")
    print(f"Selected master: {label}  (technical recommendation; listen before release)")
    outcome = session.export(args.out, [f.strip() for f in args.formats.split(",") if f.strip()],
                             overwrite=args.overwrite, progress=progress.sub(0.85, 1.0))
    sys.stderr.write("\n")
    print(json.dumps({"status": outcome.status, "published": outcome.published, "errors": outcome.errors,
                      "report": str(session.last_report[1]) if session.last_report else None}, indent=2))
    return 0 if outcome.status == "published" else 2


__all__ = ["master_command", "build_parser", "Path"]
