"""Detection and optional, user-approved private installation of FFmpeg.

Order of discovery:

1. ``AUDIO_MASTERING_FFMPEG`` environment variable (explicit override)
2. a working system FFmpeg on ``PATH``
3. a copy previously installed into the private tools directory

Downloading happens only after explicit user approval. The archive is
verified against a pinned SHA-256 checksum from ``assets/ffmpeg_sources.json``
before anything is installed. System packages are never touched and no
administrator rights are needed.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import platform
import shutil
import ssl
import stat
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import paths
from .audio_io import _subprocess_flags
from .jobs import CancelToken, CancelledError

WHY_NEEDED = (
    "FFmpeg is needed to export MP3 and M4A (AAC) files, to verify those files by decoding them, "
    "and to import compressed formats such as MP3 or M4A. WAV export and WAV/FLAC/AIFF import "
    "work without it."
)

_cache: dict[str, Optional[str]] = {}


class FFmpegInstallError(Exception):
    pass


@dataclass
class FFmpegStatus:
    path: Optional[str]
    source: str          # environment | system | private | missing
    version: str = ""
    has_mp3: bool = False
    has_aac: bool = False

    @property
    def available(self) -> bool:
        return self.path is not None

    def describe(self) -> str:
        if not self.path:
            return "FFmpeg not found. " + WHY_NEEDED
        enc = ", ".join(n for n, ok in (("MP3", self.has_mp3), ("AAC", self.has_aac)) if ok) or "no lossy encoders"
        return f"FFmpeg {self.version} ({self.source}): {self.path} [{enc}]"


def exe_name() -> str:
    return "ffmpeg.exe" if os.name == "nt" else "ffmpeg"


def private_install_dir() -> Path:
    return paths.tools_dir() / "ffmpeg"


def private_binary() -> Path:
    return private_install_dir() / exe_name()


def _probe(path: str) -> Optional[tuple[str, bool, bool]]:
    try:
        proc = subprocess.run([path, "-hide_banner", "-version"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=20, **_subprocess_flags())
        if proc.returncode != 0:
            return None
        first = proc.stdout.splitlines()[0] if proc.stdout else ""
        version = first.split(" ")[2] if first.startswith("ffmpeg version") else "unknown"
        enc = subprocess.run([path, "-hide_banner", "-encoders"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20, **_subprocess_flags()).stdout
        names = {line.split()[1] for line in enc.splitlines() if len(line.split()) > 1 and line.startswith(" ")}
        return version, "libmp3lame" in names, "aac" in names
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def status(refresh: bool = False) -> FFmpegStatus:
    if refresh:
        _cache.clear()
    candidates: list[tuple[str, str]] = []
    env = os.environ.get("AUDIO_MASTERING_FFMPEG")
    if env:
        candidates.append((env, "environment"))
    system = shutil.which("ffmpeg")
    if system:
        candidates.append((system, "system"))
    if private_binary().exists():
        candidates.append((str(private_binary()), "private"))
    for path, source in candidates:
        key = f"{source}:{path}"
        if key not in _cache:
            _cache[key] = json.dumps(_probe(path))
        probed = json.loads(_cache[key]) if _cache[key] else None
        if probed:
            return FFmpegStatus(path, source, probed[0], probed[1], probed[2])
    return FFmpegStatus(None, "missing")


def find_ffmpeg() -> Optional[str]:
    return status().path


# --------------------------------------------------------------------------- download


def platform_key() -> Optional[str]:
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    if arch is None:
        return None
    if sys.platform.startswith("linux"):
        return f"linux-{arch}"
    if sys.platform == "darwin":
        return f"darwin-{arch}"
    if sys.platform == "win32" and arch == "x64":
        return "win32-x64"
    return None


def load_manifest(path: Optional[Path] = None) -> dict:
    path = path or (paths.assets_dir() / "ffmpeg_sources.json")
    return json.loads(Path(path).read_text(encoding="utf-8"))


def download_plan(manifest: Optional[dict] = None) -> dict:
    manifest = manifest or load_manifest()
    key = platform_key()
    if key is None or key not in manifest.get("platforms", {}):
        raise FFmpegInstallError(
            f"No verified FFmpeg build is available for this system ({sys.platform}, {platform.machine()}). "
            "Install FFmpeg with your system package manager and restart the application.")
    entry = dict(manifest["platforms"][key])
    entry["platform"] = key
    entry["version"] = manifest.get("version", "")
    entry["license"] = manifest.get("license", "")
    return entry


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def install(progress: Optional[Callable[[float, str], None]] = None, cancel: Optional[CancelToken] = None,
            manifest: Optional[dict] = None, opener=None) -> FFmpegStatus:
    """Download, verify and install FFmpeg into the private tools directory.

    Must only be called after the user approved the download.
    """
    entry = download_plan(manifest)
    report = progress or (lambda f, m: None)
    tmp_dir = paths.tools_dir() / "download"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    archive = tmp_dir / (Path(entry["url"]).name + ".part")
    try:
        report(0.0, f"Downloading FFmpeg {entry['version']} for {entry['platform']}")
        open_url = opener or (lambda url: urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": "audio-mastering-ffmpeg-installer"}),
            timeout=60, context=_ssl_context()))
        try:
            response = open_url(entry["url"])
        except Exception as exc:
            raise FFmpegInstallError(f"Download failed: {exc}. Check the internet connection or install "
                                     "FFmpeg with your system package manager.") from exc
        total = int(entry.get("size") or 0)
        done = 0
        with response, open(archive, "wb") as out:
            while True:
                if cancel is not None and cancel.cancelled:
                    raise CancelledError("FFmpeg download cancelled")
                block = response.read(1 << 16)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if total:
                    report(min(0.9, 0.9 * done / total), f"Downloading FFmpeg ({done / 1e6:.1f} / {total / 1e6:.1f} MB)")
        report(0.92, "Verifying SHA-256 checksum")
        digest = sha256_file(archive)
        if digest.lower() != entry["sha256"].lower():
            raise FFmpegInstallError(
                f"Checksum mismatch for the downloaded FFmpeg (expected {entry['sha256']}, got {digest}). "
                "The file was discarded and nothing was installed.")
        target_dir = private_install_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        staged = target_dir / (exe_name() + ".new")
        if entry.get("archive") == "gzip":
            with gzip.open(archive, "rb") as src, open(staged, "wb") as dst:
                shutil.copyfileobj(src, dst)
        else:
            shutil.copyfile(archive, staged)
        staged.chmod(staged.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(staged, private_binary())
        (target_dir / "INSTALLED.json").write_text(json.dumps({
            "version": entry["version"], "platform": entry["platform"], "url": entry["url"],
            "sha256": entry["sha256"], "license": entry["license"]}, indent=2), encoding="utf-8")
        report(0.97, "Testing installed FFmpeg")
        result = status(refresh=True)
        if result.source not in ("private", "system", "environment") or not result.available:
            raise FFmpegInstallError("FFmpeg was installed but could not be started on this system.")
        report(1.0, "FFmpeg installed")
        return result
    finally:
        try:
            archive.unlink()
        except OSError:
            pass


def uninstall_private() -> None:
    shutil.rmtree(private_install_dir(), ignore_errors=True)
    _cache.clear()
