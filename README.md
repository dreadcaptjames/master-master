# Audio Mastering

An offline, cross-platform desktop application that masters finished stereo mixes. It analyses the
complete recording, decides which processing is justified, renders one master or three candidates,
re-evaluates and optionally revises its own decisions, and exports verified WAV, MP3 and M4A files for
your final listening approval.

* Runs entirely on your computer. No account, subscription, cloud processing or network connection is
  needed for mastering. Audio is never uploaded.
* Windows 10/11, Linux (including Arch Linux and CachyOS, Wayland and X11) and macOS (Intel and Apple
  Silicon) from one Python code base.
* The original recording is never modified or overwritten.

> Technical measurements and scores are not a substitute for listening. Always compare the original and
> the master at matched loudness on trusted monitoring before a commercial release.

## Workflow

1. **Mastering** workspace: *Import Mix* (WAV, AIFF, FLAC; MP3/M4A when FFmpeg is available). An
   optional *Reference Track* enables bounded reference EQ.
2. Review the whole-song technical analysis and quality flags.
3. Choose a profile (**Dynamic** ≈ -15 LUFS, **Balanced** ≈ -13 LUFS, **Loud** ≈ -10 LUFS) and adjust the
   intent sliders: target loudness, true-peak ceiling, maximum limiting, compression strength, reference
   EQ influence and tonal character (Warmer ↔ Neutral ↔ Brighter). Save your own profiles.
4. Choose processing options (tonal EQ, dynamic EQ, multiband, low-frequency stereo stabilisation,
   optional harmonic enhancement, adaptive revisions, three candidates) and press **Master**. Work runs in
   the background with progress and **Cancel**; a failed or cancelled render leaves the previous result
   intact.
5. **Analysis**: original vs master measurements, whole-song dynamics timeline (loudness, RMS, crest
   factor, compressor and limiter gain reduction), descriptive passages (click to seek), tonal-balance
   change and stereo data.
6. **Candidate Comparison**: Dynamic / Balanced / Dense candidates with measurements, transparent
   technical scores, revision history, a recommendation, synchronised A/B listening (60 ms crossfade,
   optional attenuation-only loudness matching) and explicit **Approve as Final Master**. Approval is only
   needed to choose between candidates: when a single master is rendered it can be exported directly.
7. **Export**: choose formats (WAV 16-bit with TPDF dither, 24-bit, 32-bit float; MP3 320 kbps; M4A AAC
   256 kbps), sample rate (source rate kept unless you choose otherwise) and destination. Files are
   rendered in a private staging area, re-opened and verified, then published. The destination receives
   only the final audio files; existing files are never replaced silently.
8. **Processing Details**: every stage with status (applied, bypassed, partially applied, flagged,
   failed), the measurements behind each decision, parameters, warnings, render history and diagnostics.
   JSON and HTML engineering reports are kept in the private workspace.
9. **Appearance**: five themes (Dark Navy, Graphite, Dark Red, Light, High Contrast), accent, waveform and
   meter colours, density, text size, contrast and animation. Changes apply immediately and persist.

Keyboard: `Space` play/pause, `Left`/`Right` seek 5 s, `A` switch original/master, `Ctrl+O` import,
`Ctrl+Return` master, `Esc` cancel, `Ctrl+1` … `Ctrl+6` switch workspaces, `F1` lists all shortcuts.
Drag a file onto the window (or click the empty waveform) to import it. The sidebar tracks your progress
(import → master → listen & approve → export), and completions or failures appear as notifications.

## Run from source

Requires Python 3.11–3.13.

```bash
python scripts/bootstrap.py --run        # creates .venv (uv if available), installs requirements, starts the app
```

or manually:

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m audio_mastering [optional-mix.wav]
```

Headless mastering with the same engine:

```bash
python -m audio_mastering master mix.wav --out Masters --profile Balanced --formats wav24,mp3 --candidates
```

## Build a standalone application

PyInstaller does not cross-compile, so build on each target system:

| System | Command | Result |
| --- | --- | --- |
| Windows 10/11 | double-click `BUILD_WINDOWS.bat` | `dist-release/AudioMastering-<ver>-windows-x64.zip` |
| Linux / Arch / CachyOS | `./BUILD_LINUX.sh` | `dist-release/AudioMastering-<ver>-linux-<arch>.tar.gz` |
| macOS (Intel / Apple Silicon) | double-click `BUILD_MACOS.command` | `dist-release/AudioMastering-<ver>-macos-<arch>.zip` |

Each script creates a private build environment (never touching the system Python), installs the
dependencies, runs the tests (reporting passed, skipped and failed separately), packages the application
with icons and themes, runs a startup smoke test of the packaged program, writes the archive plus a
`.sha256` checksum, and keeps a full log in `build/logs/`. See [docs/BUILDING.md](docs/BUILDING.md).

A source archive is produced with `python scripts/build_release.py`.

## FFmpeg

WAV export and WAV/FLAC/AIFF import work without FFmpeg. MP3/M4A export (and decoding them for
verification) need FFmpeg. The application uses a system FFmpeg if present; otherwise the Export workspace
explains why it is needed and, only with your approval, downloads a pinned static build for your OS/CPU,
verifies its SHA-256 checksum and installs it in the application's private tools folder (no administrator
rights, no system changes). After installation it works offline.

## Tests

```bash
pip install -r requirements-build.txt
python -m pytest            # GUI tests run offscreen; FFmpeg/platform-specific tests are skipped when not applicable
RUN_PACKAGING_TESTS=1 python -m pytest -k pyinstaller   # opt-in full packaging test
```

## Documentation

* [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md) – what is measured, decision thresholds, score weights
* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) – module structure and data flow
* [docs/BUILDING.md](docs/BUILDING.md) – local builds, signing and notarisation
* [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) – audio devices, Qt platforms, FFmpeg, builds

## Where files are stored

| Purpose | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Preferences, profiles | `%APPDATA%\AudioMastering` | `~/Library/Application Support/AudioMastering` | `~/.config/audio-mastering` |
| Workspace (reports, staging, backups, logs, private FFmpeg) | `%LOCALAPPDATA%\AudioMastering` | `~/Library/Application Support/AudioMastering/Data` | `~/.local/share/audio-mastering` |

Set `AUDIO_MASTERING_HOME` to relocate both (used by the tests).

## License

MIT for this application's source. The optional FFmpeg download is licensed separately (GPL); see
`assets/ffmpeg_sources.json`.
