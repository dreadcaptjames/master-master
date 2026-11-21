# Troubleshooting

## The application does not start (Linux)

* `qt.qpa.plugin: Could not load the Qt platform plugin "xcb"` or missing `libEGL.so.1`:
  install the Qt runtime libraries — Arch/CachyOS: `sudo pacman -S libglvnd libxkbcommon fontconfig
  xcb-util-cursor`; Debian/Ubuntu: `sudo apt install libegl1 libxkbcommon0 libxkbcommon-x11-0
  libfontconfig1 libxcb-cursor0`.
* Force a platform: `QT_QPA_PLATFORM=wayland ./AudioMastering` or `QT_QPA_PLATFORM=xcb ./AudioMastering`.
* `python scripts/diagnostics.py` prints versions, paths, FFmpeg, audio back ends and devices.

## No sound / wrong output device

* Choose the device in the transport bar (*Output*) and press ⟳ to refresh after plugging in hardware.
  The playback position is kept when the device changes.
* Linux with PipeWire: playback goes through PipeWire's PulseAudio or ALSA compatibility layer, which
  miniaudio uses automatically. Make sure `pipewire-pulse` (or `pipewire-alsa`) is installed.
* If the device cannot be opened, the status bar shows the error; the rest of the app keeps working.

## MP3 / M4A export is disabled

FFmpeg is missing. Open the Export workspace and use *Install FFmpeg…* (download only after your
approval, SHA-256 verified, installed privately) or install it with your package manager
(`pacman -S ffmpeg`, `apt install ffmpeg`, `brew install ffmpeg`) and press *Check Again*.
Unsupported CPU architectures (e.g. 32-bit) must use a system FFmpeg.

FFmpeg download fails with a certificate error on macOS: run *Install Certificates.command* from your
Python installation folder, or install FFmpeg with Homebrew.

## "Target loudness not reached"

This is deliberate: reaching the target would need more limiting than the *Maximum limiting* slider
allows. Raise maximum limiting or compression strength, or accept the more dynamic result.

## Encoded true-peak warning on MP3/M4A

Lossy encoding can create inter-sample peaks above the WAV master's ceiling. The export report states
the measured overshoot. Use a lower ceiling (e.g. -1.5 dBTP) if your distributor requires a strict
limit for lossy files.

## Export says files already exist

Existing masters are never replaced silently. Choose *Keep Both* (numbered names) or *Replace*, which
moves the old file to the private backup folder. *Restore Files Replaced by Last Export* puts it back.

## Build problems

* Check `build/logs/build-*.log` — the console shows the failing step and a hint.
* Windows: "Python was not found" — install from python.org and tick *Add to PATH*, or install
  `uv`. UTF-8 is enforced by the script; no CP1252 configuration is needed.
* Arch/CachyOS: `ensurepip` missing — install `uv` (`pacman -S uv`) or `python-virtualenv`.
* Tests failing only in a headless build: the GUI tests use the `offscreen` Qt platform; if Qt cannot
  start at all they are reported as **skipped**, never as passed.
* macOS: "app is damaged / cannot be opened" on other Macs — sign and notarise (see BUILDING.md), or
  right-click → Open on your own machine.

## Where are reports and logs?

*Processing Details → Open Workspace Folder*. Reports, logs, staging, backups and the private FFmpeg are
kept there, never in the export destination.
