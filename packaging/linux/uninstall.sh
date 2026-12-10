#!/usr/bin/env bash
# Removes the per-user installation. Preferences, reports and the private FFmpeg are kept in
# ~/.config/audio-mastering and ~/.local/share/audio-mastering; delete those folders to remove them too.
set -euo pipefail
rm -rf "$HOME/.local/opt/AudioMastering"
rm -f "$HOME/.local/bin/audio-mastering"
rm -f "$HOME/.local/share/applications/audio-mastering.desktop"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/audio-mastering.png"
echo "Audio Mastering removed."
