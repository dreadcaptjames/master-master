#!/usr/bin/env bash
# Local build for macOS (Intel and Apple Silicon - builds for the architecture of the Python used).
# Produces dist/AudioMastering.app and dist-release/AudioMastering-<version>-macos-<arch>.zip + .sha256.
# Double-click in Finder or run from Terminal. Extra arguments go to scripts/build_local.py.
# Distribution outside your own machines requires code signing and notarization; see docs/BUILDING.md.
set -u
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
cd "$(dirname "$0")"

if [ "$(uname -s)" != "Darwin" ]; then
    echo "This script is for macOS. Use BUILD_LINUX.sh on Linux or BUILD_WINDOWS.bat on Windows." >&2
    exit 1
fi

PY=""
for candidate in python3.13 python3.12 python3.11 python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
    if command -v "$candidate" >/dev/null 2>&1 && \
       "$candidate" -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' 2>/dev/null; then
        PY="$(command -v "$candidate")"
        break
    fi
done
if [ -z "$PY" ]; then
    if command -v uv >/dev/null 2>&1; then
        exec uv run --no-project --python 3.12 scripts/build_local.py "$@"
    fi
    echo "ERROR: Python 3.11-3.13 is required. Install it from python.org or with Homebrew (brew install python@3.12)." >&2
    read -r -p "Press Return to close." _ || true
    exit 1
fi
echo "Using $PY ($("$PY" --version 2>&1)) on $(uname -m)"
"$PY" scripts/build_local.py "$@"
status=$?
[ $status -ne 0 ] && echo "Build failed. See build/logs/ for details." >&2
if [ -t 0 ] && [ -z "${CI:-}" ]; then read -r -p "Press Return to close." _ || true; fi
exit $status
