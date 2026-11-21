#!/usr/bin/env bash
# Local build for Linux (including Arch Linux and CachyOS).
# Creates a private build environment, runs the tests, packages with PyInstaller,
# smoke-tests the result and writes dist-release/AudioMastering-<version>-linux-<arch>.tar.gz + .sha256.
# Never uses sudo, never modifies the system Python. Extra arguments are passed to scripts/build_local.py
# (e.g. --skip-tests, --dry-run, --python /usr/bin/python3.12, --fresh).
set -u
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
cd "$(dirname "$(readlink -f "$0")")"

if [ "$(uname -s)" != "Linux" ]; then
    echo "This script is for Linux. Use BUILD_MACOS.command on macOS or BUILD_WINDOWS.bat on Windows." >&2
    exit 1
fi

pick_python() {
    for candidate in python3.13 python3.12 python3.11 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' 2>/dev/null; then
                command -v "$candidate"
                return 0
            fi
        fi
    done
    return 1
}

PY="$(pick_python || true)"
if [ -z "$PY" ]; then
    if command -v uv >/dev/null 2>&1; then
        echo "No system Python 3.11-3.13 found; using a uv-managed Python 3.12 (installed in your user cache, not system-wide)."
        exec uv run --no-project --python 3.12 scripts/build_local.py "$@"
    fi
    echo "ERROR: Python 3.11, 3.12 or 3.13 is required." >&2
    echo "  Arch/CachyOS:  sudo pacman -S python uv        (run it yourself; this script never uses sudo)" >&2
    echo "  Debian/Ubuntu: sudo apt install python3 python3-venv" >&2
    echo "  Fedora:        sudo dnf install python3" >&2
    exit 1
fi

# Arch-based systems: system Python is "externally managed" (PEP 668); the build always
# uses its own environment under build/, so nothing is installed into the system.
if [ -f /etc/arch-release ] && ! command -v uv >/dev/null 2>&1; then
    echo "Note: installing 'uv' (pacman -S uv) is recommended for fast, robust environments on Arch/CachyOS."
fi

# Qt needs a few shared libraries at build and run time (smoke test runs offscreen).
missing=""
for lib in libEGL.so.1 libxkbcommon.so.0 libfontconfig.so.1; do
    if ! ldconfig -p 2>/dev/null | grep -q "$lib"; then missing="$missing $lib"; fi
done
if [ -n "$missing" ]; then
    echo "Warning: Qt runtime libraries not found:$missing"
    echo "  Arch/CachyOS: sudo pacman -S libglvnd libxkbcommon fontconfig   Debian/Ubuntu: sudo apt install libegl1 libxkbcommon0 libfontconfig1"
fi

echo "Using $PY ($("$PY" --version 2>&1))"
"$PY" scripts/build_local.py "$@"
status=$?
if [ $status -ne 0 ]; then
    echo "Build failed (exit $status). See build/logs/ for the full log." >&2
fi
exit $status
