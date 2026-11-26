"""Application-level session state shared by the GUI and command line.

Holds the imported mix, reference, analysis, rendered masters, the user's
selection and approval, and the private session workspace. All heavy
methods accept a :class:`~audio_mastering.jobs.Progress` so they can run on
background workers with progress and cancellation.
"""

from __future__ import annotations

import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from . import adaptive, candidates, dynamics, ffmpeg_manager, paths, reports
from .analysis import AnalysisResult, analyze
from .audio_io import AudioData, load_audio
from .engine import MasteringSettings, MasterResult, ReferenceTrack, StageCache
from .export import ExportOutcome, ExportRequest, export_master
from .jobs import Progress, ProgressAggregator, null_progress, parallel_workers

ORIGINAL = "Original"


class MasteringSession:
    def __init__(self, workspace: Optional[Path] = None):
        self.id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        self.session_dir = (workspace or paths.workspace_dir()) / "sessions" / self.id
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.source: Optional[AudioData] = None
        self.reference: Optional[ReferenceTrack] = None
        self.reference_audio: Optional[AudioData] = None
        self.analysis: Optional[AnalysisResult] = None
        self.passages: list[dynamics.Passage] = []
        self.results: dict[str, MasterResult] = {}
        self.recommendation: Optional[dict] = None
        self.selected_label: Optional[str] = None
        self.approved_label: Optional[str] = None
        self.last_settings: Optional[MasteringSettings] = None
        self.render_history: list[dict] = []
        self.export_history: list[dict] = []
        self.cache = StageCache()
        self.last_report: Optional[tuple[Path, Path]] = None

    # ------------------------------------------------------------- import
    def load_source(self, path: str | Path, progress: Optional[Progress] = None) -> AnalysisResult:
        progress = progress or null_progress()
        progress.update(0.0, "Reading audio file")
        audio = load_audio(path)
        progress.update(0.1, "Analysing the complete recording")
        result = analyze(audio.samples, audio.sample_rate, progress.sub(0.1, 0.95))
        passages = dynamics.find_passages(result)
        # Commit only after everything succeeded (previous state stays intact on failure).
        self.source, self.analysis, self.passages = audio, result, passages
        self.results, self.recommendation = {}, None
        self.selected_label = self.approved_label = None
        self.cache.clear()
        progress.update(1.0, "Analysis complete")
        return result

    def set_source_audio(self, audio: AudioData, progress: Optional[Progress] = None) -> AnalysisResult:
        progress = progress or null_progress()
        result = analyze(audio.samples, audio.sample_rate, progress)
        self.source, self.analysis, self.passages = audio, result, dynamics.find_passages(result)
        self.results, self.recommendation = {}, None
        self.selected_label = self.approved_label = None
        self.cache.clear()
        return result

    def load_reference(self, path: str | Path, progress: Optional[Progress] = None) -> AnalysisResult:
        progress = progress or null_progress()
        audio = load_audio(path)
        result = analyze(audio.samples, audio.sample_rate, progress.sub(0.05, 1.0))
        self.reference_audio = audio
        self.reference = ReferenceTrack(audio.samples, audio.sample_rate, audio.name, result)
        self.cache.clear()
        return result

    def clear_reference(self) -> None:
        self.reference = None
        self.reference_audio = None
        self.cache.clear()

    def reference_info(self) -> Optional[dict]:
        return self.reference_audio.info() if self.reference_audio else None

    def passage_dicts(self) -> list[dict]:
        return dynamics.passages_to_dicts(self.passages)

    # ------------------------------------------------------------- mastering
    def run_mastering(self, settings: MasteringSettings, progress: Optional[Progress] = None) -> dict[str, MasterResult]:
        """Render one master or three candidates. Previous results stay intact on failure/cancel."""
        if self.source is None or self.analysis is None:
            raise RuntimeError("Import a mix before mastering.")
        progress = progress or null_progress()
        started = time.time()
        user = settings.copy()
        user.clamp()
        audio, sr = self.source.samples, self.source.sample_rate
        new_results: dict[str, MasterResult] = {}
        if user.generate_candidates:
            defs = candidates.CANDIDATES
            workers = parallel_workers(audio.shape[0], len(defs))
            agg = ProgressAggregator(progress, len(defs))

            def render(i: int, d) -> MasterResult:
                label = candidates.candidate_label(d)
                sub = agg.child(i)
                sub.update(0.0, f"Rendering candidate {label}")
                cand_settings = d.derive(user)
                return adaptive.master_adaptive(audio, sr, cand_settings, self.analysis, self.reference,
                                                label, cand_settings, sub, self.cache, self.passages)

            if workers > 1:
                # Each candidate is rendered independently; NumPy/SciPy release the GIL
                # for the heavy work, so threads give real parallelism here.
                with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="candidate") as pool:
                    futures = [pool.submit(render, i, d) for i, d in enumerate(defs)]
                    try:
                        rendered = [f.result() for f in futures]
                    except BaseException:
                        if progress.cancel is not None:
                            progress.cancel.cancel()
                        raise
            else:
                rendered = [render(i, d) for i, d in enumerate(defs)]
            for r in rendered:
                new_results[r.label] = r
        else:
            label = "Master"
            new_results[label] = adaptive.master_adaptive(audio, sr, user, self.analysis, self.reference, label, user,
                                                          progress, self.cache, self.passages)
        # Candidates were revised against their own objectives; the comparison and
        # recommendation score every candidate against the user's requested intent.
        for r in new_results.values():
            r.score = candidates.score(r, user)
        recommendation = candidates.recommend(list(new_results.values()), user)
        # commit
        self.results = new_results
        self.recommendation = recommendation
        self.selected_label = recommendation.get("recommended") or next(iter(new_results))
        self.approved_label = None
        self.last_settings = user
        self.render_history.append({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "duration_seconds": round(time.time() - started, 2),
            "settings": user.to_dict(), "results": {k: {"score": v.score.get("total") if v.score else None,
                                                        "integrated_lufs": v.metrics["integrated_lufs"],
                                                        "true_peak_dbtp": v.metrics["true_peak_dbtp"],
                                                        "revisions": len(v.revisions)} for k, v in new_results.items()},
            "recommended": recommendation.get("recommended"),
        })
        try:
            self.write_reports()
        except OSError:
            pass  # reports are diagnostic; never fail a successful render because of them
        progress.update(1.0, "Mastering complete")
        return new_results

    def selected_result(self) -> Optional[MasterResult]:
        return self.results.get(self.selected_label) if self.selected_label else None

    def select(self, label: str) -> None:
        if label not in self.results:
            raise KeyError(label)
        if label != self.selected_label:
            self.approved_label = None  # approval belongs to a specific master
        self.selected_label = label

    def approve(self, label: Optional[str] = None) -> str:
        label = label or self.selected_label
        if label not in self.results:
            raise RuntimeError("Render and select a master before approving.")
        self.selected_label = label
        self.approved_label = label
        return label

    def revoke_approval(self) -> None:
        self.approved_label = None

    @property
    def single_master(self) -> bool:
        """True when the last render produced one master (candidate generation off)."""
        return len(self.results) == 1 and not (self.last_settings and self.last_settings.generate_candidates)

    @property
    def requires_approval(self) -> bool:
        """Explicit approval is only needed to choose between several candidates."""
        return bool(self.results) and not self.single_master

    @property
    def export_label(self) -> Optional[str]:
        """The master that export will use, or None if export is not yet allowed."""
        if self.approved_label in self.results:
            return self.approved_label
        if self.single_master:
            return next(iter(self.results))
        return None

    # ------------------------------------------------------------- export
    def export(self, destination: str | Path, formats: list[str], output_sample_rate: Optional[int] = None,
               dither: bool = True, overwrite: str = "suffix", progress: Optional[Progress] = None) -> ExportOutcome:
        label = self.export_label
        if label is None:
            raise RuntimeError("Several candidates were rendered: approve the final master after listening "
                               "before exporting.")
        result = self.results[label]
        status = ffmpeg_manager.status()
        request = ExportRequest(audio=result.audio, sample_rate=result.sample_rate, base_name=self.source.name,
                                destination=Path(destination), formats=list(formats),
                                output_sample_rate=output_sample_rate, dither=dither, overwrite=overwrite,
                                ceiling_dbtp=result.settings.true_peak_ceiling, ffmpeg=status.path)
        outcome = export_master(request, self.session_dir, progress)
        self.export_history.append(outcome.to_dict() | {"master": label, "formats": list(formats),
                                                        "destination": str(destination)})
        exp_stage = result.stage("export")
        if exp_stage is not None:
            exp_stage.status = {"published": "applied", "validation_failed": "failed", "failed": "failed",
                                "cancelled": "bypassed"}.get(outcome.status, "pending")
            warn = [w for r in outcome.reports for w in r.warnings]
            if outcome.status == "published" and warn:
                exp_stage.status = "flagged"
            exp_stage.summary = f"Export {outcome.status}: {len(outcome.published)} file(s)."
            exp_stage.reasons = outcome.errors + warn
            exp_stage.measurements = {"files": [r.to_dict() for r in outcome.reports]}
        try:
            self.write_reports()
        except OSError:
            pass
        return outcome

    def write_reports(self) -> tuple[Path, Path]:
        self.last_report = reports.write_reports(self)
        return self.last_report

    def cleanup(self) -> None:
        """Remove session temporaries (keeps reports)."""
        for sub in ("exports", "decode"):
            shutil.rmtree(self.session_dir / sub, ignore_errors=True)
