"""Audio file import and lossless writing.

Lossless formats supported by libsndfile (WAV, AIFF, FLAC, OGG...) are read
directly. Other formats (MP3, M4A/AAC, ...) are decoded with FFmpeg into a
temporary file inside the private workspace.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

from . import paths

LOSSLESS_EXTENSIONS = {".wav", ".wave", ".aif", ".aiff", ".aifc", ".flac", ".ogg", ".oga", ".w64", ".rf64", ".caf"}
FFMPEG_EXTENSIONS = {".mp3", ".m4a", ".aac", ".mp4", ".opus", ".wma", ".alac", ".webm", ".mka"}
SUPPORTED_EXTENSIONS = sorted(LOSSLESS_EXTENSIONS | FFMPEG_EXTENSIONS)

MIN_DURATION_SECONDS = 1.0


class AudioImportError(Exception):
    """Raised when an audio file cannot be imported."""


@dataclass
class AudioData:
    """In-memory audio. ``samples`` is float32 with shape (frames, 2)."""

    samples: np.ndarray
    sample_rate: int
    path: Optional[Path] = None
    source_channels: int = 2
    source_format: str = ""
    source_subtype: str = ""
    file_size: int = 0
    sha256: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def frames(self) -> int:
        return int(self.samples.shape[0])

    @property
    def duration(self) -> float:
        return self.frames / float(self.sample_rate)

    @property
    def name(self) -> str:
        return self.path.stem if self.path else "untitled"

    def info(self) -> dict:
        return {
            "path": str(self.path) if self.path else None,
            "name": self.name,
            "duration_seconds": round(self.duration, 3),
            "sample_rate": self.sample_rate,
            "frames": self.frames,
            "source_channels": self.source_channels,
            "channel_configuration": _channel_label(self.source_channels),
            "format": self.source_format,
            "subtype": self.source_subtype,
            "file_size_bytes": self.file_size,
            "sha256": self.sha256,
            "notes": list(self.notes),
        }


def _channel_label(channels: int) -> str:
    return {1: "Mono (processed as dual-mono stereo)", 2: "Stereo"}.get(channels, f"{channels} channels")


def file_sha256(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def to_stereo(samples: np.ndarray) -> np.ndarray:
    samples = np.asarray(samples)
    if samples.ndim == 1:
        samples = samples[:, None]
    channels = samples.shape[1]
    if channels == 1:
        return np.repeat(samples, 2, axis=1)
    if channels == 2:
        return samples
    raise AudioImportError(
        f"The file has {channels} channels. Only mono and stereo material can be mastered; "
        "please supply a stereo mixdown."
    )


def load_audio(path: str | os.PathLike, ffmpeg_path: Optional[str] = None) -> AudioData:
    """Load an audio file as float32 stereo. The source file is opened read-only."""
    path = Path(path)
    if not path.is_file():
        raise AudioImportError(f"File not found: {path}")
    ext = path.suffix.lower()
    notes: list[str] = []
    try:
        info = sf.info(str(path))
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        fmt, subtype, channels = info.format, info.subtype, info.channels
    except Exception as exc:  # libsndfile could not read it - try FFmpeg
        if ffmpeg_path is None:
            from .ffmpeg_manager import find_ffmpeg

            ffmpeg_path = find_ffmpeg()
        if ffmpeg_path is None:
            raise AudioImportError(
                f"'{path.name}' is not a format that can be read without FFmpeg ({ext or 'unknown'}). "
                "Install FFmpeg from the Export workspace or convert the file to WAV/FLAC."
            ) from exc
        data, sr, channels, fmt = decode_with_ffmpeg(path, ffmpeg_path)
        subtype = "decoded"
        notes.append("Decoded with FFmpeg; lossy sources limit achievable quality.")
    if (ext in FFMPEG_EXTENSIONS or "MPEG" in str(subtype).upper() or str(fmt).upper() in ("MP3", "OGG")) and not notes:
        notes.append("Lossy source format; mastering cannot restore detail removed by the encoder.")
    if data.shape[0] < int(MIN_DURATION_SECONDS * sr):
        raise AudioImportError(f"'{path.name}' is shorter than {MIN_DURATION_SECONDS:.0f} second.")
    if not np.all(np.isfinite(data)):
        data = np.nan_to_num(data, nan=0.0, posinf=1.0, neginf=-1.0)
        notes.append("Non-finite sample values were replaced with zeros.")
    stereo = np.ascontiguousarray(to_stereo(data), dtype=np.float32)
    return AudioData(
        samples=stereo,
        sample_rate=int(sr),
        path=path,
        source_channels=int(channels),
        source_format=str(fmt),
        source_subtype=str(subtype),
        file_size=path.stat().st_size,
        sha256=file_sha256(path),
        notes=notes,
    )


def decode_with_ffmpeg(path: Path, ffmpeg_path: str) -> tuple[np.ndarray, int, int, str]:
    """Decode any FFmpeg-readable file to float32 using a private temp WAV."""
    tmp_dir = paths.workspace_dir() / "decode"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(suffix=".wav", dir=tmp_dir)
    os.close(fd)
    try:
        cmd = [ffmpeg_path, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
               "-map", "0:a:0", "-c:a", "pcm_f32le", tmp_name]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              **_subprocess_flags())
        if proc.returncode != 0:
            raise AudioImportError(f"FFmpeg could not decode '{path.name}': {proc.stderr.strip()[-400:]}")
        info = sf.info(tmp_name)
        data, sr = sf.read(tmp_name, dtype="float32", always_2d=True)
        return data, int(sr), int(info.channels), path.suffix.lstrip(".").upper()
    finally:
        try:
            os.remove(tmp_name)
        except OSError:
            pass


def _subprocess_flags() -> dict:
    """Hide console windows for child processes on Windows."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def write_wav(path: str | os.PathLike, samples: np.ndarray, sample_rate: int, subtype: str = "PCM_24") -> None:
    """Write already-quantised/dithered float samples to a WAV file."""
    sf.write(str(path), np.asarray(samples), int(sample_rate), subtype=subtype, format="WAV")
