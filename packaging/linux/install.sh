#!/usr/bin/env bash
# Installs Audio Mastering for the current user (no root needed):
#   program  -> ~/.local/opt/AudioMastering
#   launcher -> ~/.local/share/applications/audio-mastering.desktop (+ icon)
#   command  -> ~/.local/bin/audio-mastering
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$(mkdir -p "$HOME/.local/opt" && cd "$HOME/.local/opt" && pwd)/AudioMastering"
if [ ! -x "$HERE/AudioMastering/AudioMastering" ]; then
    echo "AudioMastering/AudioMastering not found next to this script." >&2
    exit 1
fi
echo "Installing to $DEST"
rm -rf "$DEST.new"
cp -a "$HERE/AudioMastering" "$DEST.new"
rm -rf "$DEST"
mv "$DEST.new" "$DEST"
mkdir -p "$HOME/.local/bin"
ln -sf "$DEST/AudioMastering" "$HOME/.local/bin/audio-mastering"
"$DEST/AudioMastering" --install-desktop-entry
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" || true
echo "Done. Start 'Audio Mastering' from your application menu, or run: audio-mastering"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: add ~/.local/bin to PATH to use the command." ;; esac
