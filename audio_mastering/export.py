"""Staged, verified export and protected publication of final masters.

Workflow:

1. Render every requested format into a private staging directory.
2. Re-open and verify each staged file (``quality_control``).
3. Only when all files pass, publish them to the destination. Existing files
   with the same name are never silently replaced: depending on the
   overwrite policy a numbered name is used, or the old file is moved to a
   private backup (restorable) before replacement.
4. If publication fails part-way, newly placed files are removed and backed
   up files are restored (rollback).

The destination receives only final audio files.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf
from scipy import signal

from . import paths
from .audio_io import _subprocess_flags
from .jobs import CancelledError, Progress, null_progress
from .quality_control import FileReport, verify_file


@dataclass(frozen=True)
class ExportFormat:
    key: str
    label: str
    extension: str
    lossy: bool
    subtype: str = ""
    bitrate: str = ""
    max_rate: int = 0


FORMATS: dict[str, ExportFormat] = {
    "wav16": ExportFormat("wav16", "WAV 16-bit PCM", ".wav", False, "PCM_16"),
    "wav24": ExportFormat("wav24", "WAV 24-bit PCM", ".wav", False, "PCM_24"),
    "wav32f": ExportFormat("wav32f", "WAV 32-bit float", ".wav", False, "FLOAT"),
    "mp3": ExportFormat("mp3", "MP3 320 kbps", ".mp3", True, bitrate="320k", max_rate=48000),
    "m4a": ExportFormat("m4a", "M4A AAC 256 kbps", ".m4a", True, bitrate="256k", max_rate=96000),
}

OVERWRITE_SUFFIX = "suffix"     # keep existing file, write Song_MASTER (2).wav
OVERWRITE_REPLACE = "replace"   # move existing file to a private backup, then replace
OVERWRITE_CANCEL = "cancel"     # abort if any conflict exists


class ExportError(Exception):
    pass


@dataclass
class ExportRequest:
    audio: np.ndarray            # approved master, float32 (frames, 2)
    sample_rate: int
    base_name: str
    destination: Path
    formats: list[str]
    output_sample_rate: Optional[int] = None   # None = keep source rate
    dither: bool = True
    overwrite: str = OVERWRITE_SUFFIX
    ceiling_dbtp: float = -1.0
    ffmpeg: Optional[str] = None
    suffix: str = "_MASTER"


@dataclass
class ExportOutcome:
    status: str = "pending"           # published | failed | cancelled | validation_failed
    published: list[str] = field(default_factory=list)
    reports: list[FileReport] = field(default_factory=list)
    backups: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    manifest_path: Optional[str] = None
    started: float = field(default_factory=time.time)
    finished: float = 0.0

    def to_dict(self) -> dict:
        return {"status": self.status, "published": self.published,
                "reports": [r.to_dict() for r in self.reports], "backups": self.backups,
                "errors": self.errors, "manifest": self.manifest_path,
                "started": self.started, "finished": self.finished}


# --------------------------------------------------------------------------- naming


def sanitize_name(name: str) -> str:
    bad = '<>:"/\\|?*'
    clean = "".join("_" if (c in bad or ord(c) < 32) else c for c in name).strip().rstrip(".")
    return clean or "master"


def planned_names(request: ExportRequest) -> list[tuple[str, str]]:
    """(format_key, file name) pairs. Several WAV depths get distinct names."""
    base = sanitize_name(request.base_name) + request.suffix
    wavs = [f for f in request.formats if FORMATS[f].extension == ".wav"]
    out = []
    for key in request.formats:
        fmt = FORMATS[key]
        tag = ""
        if fmt.extension == ".wav" and len(wavs) > 1:
            tag = {"wav16": "_16bit", "wav24": "_24bit", "wav32f": "_32float"}[key]
        out.append((key, f"{base}{tag}{fmt.extension}"))
    return out


def conflicts(request: ExportRequest) -> list[Path]:
    return [request.destination / name for _, name in planned_names(request) if (request.destination / name).exists()]


def _unique_path(path: Path, taken: set[Path]) -> Path:
    if not path.exists() and path not in taken:
        return path
    for i in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists() and candidate not in taken:
            return candidate
    raise ExportError(f"Could not find a free file name for {path.name}")


# --------------------------------------------------------------------------- rendering


def resample(audio: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out:
        return audio
    frac = Fraction(sr_out, sr_in).limit_denominator(1000)
    return signal.resample_poly(np.asarray(audio, dtype=np.float64), frac.numerator, frac.denominator, axis=0)


def tpdf_dither(audio: np.ndarray, bits: int, seed: int = 20240601) -> np.ndarray:
    """Add triangular PDF dither of +-1 LSB before integer quantisation."""
    rng = np.random.default_rng(seed)
    lsb = 1.0 / (2 ** (bits - 1))
    noise = (rng.random(audio.shape) - rng.random(audio.shape)) * lsb
    return np.asarray(audio, dtype=np.float64) + noise


def quantize(audio: np.ndarray, bits: int) -> np.ndarray:
    """Round to the integer grid for the bit depth (returns integer samples)."""
    scale = 2 ** (bits - 1)
    q = np.round(np.asarray(audio, dtype=np.float64) * scale)
    return np.clip(q, -scale, scale - 1).astype(np.int32)


def write_wav_master(path: Path, audio: np.ndarray, sr: int, fmt: ExportFormat, dither: bool) -> None:
    """Write a final WAV. Integer formats are quantised here (with TPDF dither)."""
    if fmt.subtype == "FLOAT":
        sf.write(str(path), np.asarray(audio, dtype=np.float32), sr, subtype="FLOAT", format="WAV")
        return
    bits = 16 if fmt.subtype == "PCM_16" else 24
    data = tpdf_dither(audio, bits) if dither else np.asarray(audio, dtype=np.float64)
    ints = quantize(data, bits)
    if bits == 16:
        sf.write(str(path), ints.astype(np.int16), sr, subtype="PCM_16", format="WAV")
    else:
        # libsndfile stores the top 24 bits of 32-bit integers for PCM_24
        sf.write(str(path), (ints << 8).astype(np.int32), sr, subtype="PCM_24", format="WAV")


def encoder_available(ffmpeg: str, encoder: str) -> bool:
    try:
        proc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30, **_subprocess_flags())
        return any(line.split()[1:2] == [encoder] for line in proc.stdout.splitlines() if line.strip())
    except Exception:
        return False


def encode_lossy(ffmpeg: str, source_wav: Path, target: Path, fmt: ExportFormat) -> None:
    if fmt.key == "mp3":
        codec = ["-c:a", "libmp3lame", "-b:a", fmt.bitrate, "-ac", "2"]
    else:
        codec = ["-c:a", "aac", "-b:a", fmt.bitrate, "-ac", "2", "-movflags", "+faststart"]
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source_wav),
           "-map_metadata", "-1", *codec, str(target)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          **_subprocess_flags())
    if proc.returncode != 0 or not target.exists():
        raise ExportError(f"FFmpeg failed to encode {fmt.label}: {proc.stderr.strip()[-400:]}")


# --------------------------------------------------------------------------- main export


def export_master(request: ExportRequest, session_dir: Path, progress: Optional[Progress] = None) -> ExportOutcome:
    """Stage, verify and publish the approved master in the requested formats."""
    progress = progress or null_progress()
    outcome = ExportOutcome()
    if not request.formats:
        raise ExportError("Select at least one output format.")
    unknown = [f for f in request.formats if f not in FORMATS]
    if unknown:
        raise ExportError(f"Unknown format(s): {', '.join(unknown)}")
    needs_ffmpeg = any(FORMATS[f].lossy for f in request.formats)
    if needs_ffmpeg and not request.ffmpeg:
        raise ExportError("MP3/M4A export requires FFmpeg. Install it from the Export workspace.")
    if needs_ffmpeg and "mp3" in request.formats and not encoder_available(request.ffmpeg, "libmp3lame"):
        raise ExportError("The available FFmpeg has no MP3 encoder (libmp3lame).")
    dest = Path(request.destination)
    if not dest.is_dir():
        raise ExportError(f"Destination folder does not exist: {dest}")
    existing = conflicts(request)
    if existing and request.overwrite == OVERWRITE_CANCEL:
        raise ExportError("Files already exist: " + ", ".join(p.name for p in existing))

    stamp = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    staging = session_dir / "exports" / stamp
    staging.mkdir(parents=True, exist_ok=True)
    try:
        staged = _stage(request, staging, progress.sub(0.0, 0.6), outcome)
        progress.update(0.6, "Verifying exported files")
        failed = [r for r in outcome.reports if not r.passed]
        if failed:
            outcome.status = "validation_failed"
            outcome.errors.append("Verification failed; nothing was published: " +
                                  "; ".join(f"{Path(r.path).name}: " + ", ".join(c.message for c in r.checks if c.status == "fail")
                                            for r in failed))
            return outcome
        progress.update(0.85, "Publishing to destination")
        progress.check()
        _publish(request, staged, outcome, stamp)
        outcome.status = "published"
        manifest = session_dir / "exports" / f"{stamp}.json"
        outcome.finished = time.time()
        manifest.write_text(json.dumps(outcome.to_dict(), indent=2), encoding="utf-8")
        outcome.manifest_path = str(manifest)
        _record_history(outcome)
        progress.update(1.0, "Export complete")
        return outcome
    except CancelledError:
        outcome.status = "cancelled"
        outcome.errors.append("Export cancelled; the destination folder was not changed.")
        return outcome
    except Exception as exc:
        outcome.status = "failed"
        outcome.errors.append(str(exc))
        return outcome
    finally:
        outcome.finished = outcome.finished or time.time()
        shutil.rmtree(staging, ignore_errors=True)


def _stage(request: ExportRequest, staging: Path, progress: Progress, outcome: ExportOutcome) -> list[tuple[str, Path, Path]]:
    """Write all formats to staging and verify them. Returns (key, staged, final_name)."""
    names = planned_names(request)
    sr_out = request.output_sample_rate or request.sample_rate
    master = np.asarray(request.audio, dtype=np.float64)
    resampled: dict[int, np.ndarray] = {}

    src_notes: dict[int, str] = {}

    def audio_at(rate: int) -> np.ndarray:
        if rate not in resampled:
            if rate == request.sample_rate:
                resampled[rate] = master
            else:
                converted = resample(master, request.sample_rate, rate)
                # Resampling can create new inter-sample peaks: apply a true-peak safety
                # pass that only reduces samples exceeding the ceiling.
                from .filters import db, true_peak_envelope
                from .limiting import LimiterModel, LimiterSettings

                before = float(db(true_peak_envelope(converted).max()))
                if before > request.ceiling_dbtp - 0.05:
                    converted, _ = LimiterModel(converted, rate, LimiterSettings(
                        ceiling_dbtp=request.ceiling_dbtp, safety_margin_db=0.15)).render(0.0)
                    src_notes[rate] = (f"Converted {request.sample_rate} Hz -> {rate} Hz; true-peak safety pass "
                                       f"applied ({before:.2f} dBTP after conversion).")
                else:
                    src_notes[rate] = f"Converted {request.sample_rate} Hz -> {rate} Hz (no peak correction needed)."
                resampled[rate] = converted
        return resampled[rate]

    staged = []
    total = len(names)
    for i, (key, name) in enumerate(names):
        fmt = FORMATS[key]
        progress.update(i / total, f"Rendering {fmt.label}")
        target = staging / name
        if fmt.lossy:
            rate = min(sr_out, fmt.max_rate) if fmt.max_rate else sr_out
            src = staging / f"_intermediate_{key}_{rate}.wav"
            sf.write(str(src), audio_at(rate).astype(np.float32), rate, subtype="FLOAT", format="WAV")
            progress.check()
            encode_lossy(request.ffmpeg, src, target, fmt)
            src.unlink(missing_ok=True)
        else:
            rate = sr_out
            write_wav_master(target, audio_at(rate), rate, fmt, request.dither)
        progress.check()
        progress.update((i + 0.5) / total, f"Verifying {fmt.label}")
        report = verify_file(target, key, audio_at(rate), rate, request.ceiling_dbtp, request.ffmpeg, staging, fmt.lossy)
        if fmt.lossy and rate != sr_out:
            report.checks.append(_note(f"{fmt.label} encoded at {rate} Hz (format maximum)."))
        if rate in src_notes:
            report.checks.append(_note(src_notes[rate]))
        outcome.reports.append(report)
        staged.append((key, target, Path(name)))
    return staged


def _note(msg: str):
    from .quality_control import Check

    return Check("note", "pass", msg)


def _same_device(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _publish(request: ExportRequest, staged: list[tuple[str, Path, Path]], outcome: ExportOutcome, stamp: str) -> None:
    dest = Path(request.destination)
    backup_dir = paths.data_dir() / "backups" / stamp
    placed: list[Path] = []
    backed_up: list[tuple[Path, Path]] = []
    taken: set[Path] = set()
    try:
        for key, staged_path, name in staged:
            final = dest / name.name
            if final.exists():
                if request.overwrite == OVERWRITE_REPLACE:
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    backup = backup_dir / final.name
                    shutil.move(str(final), str(backup))
                    backed_up.append((final, backup))
                    outcome.backups.append({"original": str(final), "backup": str(backup)})
                else:
                    final = _unique_path(final, taken)
            taken.add(final)
            if _same_device(staged_path.parent, dest):
                os.replace(staged_path, final)
            else:
                shutil.copyfile(staged_path, final)
                if final.stat().st_size != staged_path.stat().st_size:
                    raise ExportError(f"Copy verification failed for {final.name}")
            placed.append(final)
            for r in outcome.reports:
                if Path(r.path) == staged_path:
                    r.path = str(final)
        outcome.published = [str(p) for p in placed]
    except Exception:
        for p in placed:
            try:
                p.unlink()
            except OSError:
                pass
        for original, backup in backed_up:
            try:
                shutil.move(str(backup), str(original))
            except OSError:
                pass
        outcome.backups = []
        raise


# --------------------------------------------------------------------------- history / restore


def history_file() -> Path:
    return paths.data_dir() / "export_history.json"


def _record_history(outcome: ExportOutcome) -> None:
    hist = load_history()
    hist.append({"time": outcome.finished, "published": outcome.published, "backups": outcome.backups,
                 "manifest": outcome.manifest_path, "restored": False})
    hist = hist[-50:]
    tmp = history_file().with_suffix(".tmp")
    tmp.write_text(json.dumps(hist, indent=2), encoding="utf-8")
    os.replace(tmp, history_file())


def load_history() -> list[dict]:
    try:
        return json.loads(history_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def restore_last_replaced() -> list[str]:
    """Restore files that the most recent replacing export moved to backup.

    The newer master that replaced each file is kept in the backup area so
    nothing is lost.
    """
    hist = load_history()
    for entry in reversed(hist):
        if entry.get("backups") and not entry.get("restored"):
            restored = []
            keep = paths.data_dir() / "backups" / ("superseded-" + time.strftime("%Y%m%d-%H%M%S"))
            for item in entry["backups"]:
                original, backup = Path(item["original"]), Path(item["backup"])
                if not backup.exists():
                    continue
                if original.exists():
                    keep.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(original), str(keep / original.name))
                shutil.move(str(backup), str(original))
                restored.append(str(original))
            entry["restored"] = True
            tmp = history_file().with_suffix(".tmp")
            tmp.write_text(json.dumps(hist, indent=2), encoding="utf-8")
            os.replace(tmp, history_file())
            return restored
    return []


__all__ = ["FORMATS", "ExportFormat", "ExportRequest", "ExportOutcome", "ExportError", "export_master",
           "planned_names", "conflicts", "restore_last_replaced", "load_history", "tpdf_dither", "quantize",
           "OVERWRITE_SUFFIX", "OVERWRITE_REPLACE", "OVERWRITE_CANCEL", "math", "asdict"]
