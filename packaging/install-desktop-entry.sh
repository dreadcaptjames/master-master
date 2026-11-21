#!/usr/bin/env bash
# Installs a per-user launcher and icon for the extracted Linux build (no root needed).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HERE/AudioMastering/AudioMastering" --install-desktop-entry
