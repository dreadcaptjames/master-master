#!/usr/bin/env python3
"""Create the distributable source archive (zip and tar.gz) with SHA-256 checksums.

    python scripts/build_release.py [--out dist-release]

Includes every source, asset, script, test, example and document file; excludes
build products, environments and caches.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", ".venv", "build", "dist", "dist-release", "__pycache__", ".pytest_cache", ".mypy_cache",
                ".idea", ".vscode"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log"}


def version() -> str:
    for line in (ROOT / "audio_mastering" / "__init__.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split("=")[1].strip().strip('"')
    return "0.0.0"


def source_files() -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True,
                             text=True, encoding="utf-8", check=True).stdout
        files = [ROOT / line for line in out.splitlines() if line.strip()]
    except (OSError, subprocess.CalledProcessError):
        files = [p for p in ROOT.rglob("*") if p.is_file()]
    keep = []
    for f in files:
        rel = f.relative_to(ROOT)
        if any(part in EXCLUDE_DIRS for part in rel.parts) or f.suffix in EXCLUDE_SUFFIXES or not f.is_file():
            continue
        keep.append(f)
    return sorted(keep)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "dist-release"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = f"AudioMastering-{version()}-source"
    files = source_files()
    zpath, tpath = out / f"{base}.zip", out / f"{base}.tar.gz"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            info = zipfile.ZipInfo.from_file(f, f"{base}/{f.relative_to(ROOT).as_posix()}")
            with open(f, "rb") as fh:
                zf.writestr(info, fh.read(), zipfile.ZIP_DEFLATED)
    with tarfile.open(tpath, "w:gz") as tar:
        for f in files:
            tar.add(f, arcname=f"{base}/{f.relative_to(ROOT).as_posix()}")
    for p in (zpath, tpath):
        (p.with_name(p.name + ".sha256")).write_text(f"{sha256(p)}  {p.name}\n", encoding="utf-8")
        print(f"{p}  ({p.stat().st_size / 1e6:.1f} MB)  sha256 {sha256(p)}")
    print(f"{len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
