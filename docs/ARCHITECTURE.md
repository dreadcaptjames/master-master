# Architecture

```
audio_mastering/
  analysis.py        whole-recording measurements, flags, spectral profile, transient detection
  loudness.py        BS.1770-4 / EBU R128 loudness, LRA
  dynamics.py        passage segmentation, descriptors, before/after passage comparison
  filters.py         biquads, K-weighting, crossovers, minimum-phase FIR design, true-peak envelope
  equalization.py    tonal EQ planning, reference matching, tonal character, dynamic EQ
  compression.py     broadband and multiband compression
  limiting.py        oversampled lookahead true-peak limiter and loudness search
  stereo.py          mid/side helpers, LF stabilisation
  enhancement.py     optional harmonic saturation
  engine.py          settings, profiles, stage decisions, processing chain, metrics
  candidates.py      Dynamic/Balanced/Dense candidates, technical scoring, recommendation
  adaptive.py        problem diagnosis and bounded revision passes
  quality_control.py re-opening and verifying exported files
  export.py          staged rendering, verification, protected publication, rollback, restore
  reports.py         JSON and HTML engineering reports (private workspace only)
  session.py         application state shared by GUI and CLI
  audition.py        device-independent A/B playback engine + miniaudio output device
  spectrum.py        40-band display analyser with peak hold
  ffmpeg_manager.py  FFmpeg discovery and user-approved verified private installation
  settings.py        preferences and custom profiles (atomic JSON writes)
  themes.py          theme tokens and stylesheet generation
  paths.py           per-platform config/workspace/tools directories, bundled resources
  desktop.py         icons, Windows taskbar identity, Linux launcher
  jobs.py            progress mapping and cooperative cancellation
  cli.py             headless "master" command
  gui/               PySide6 interface (context, workers, player, custom views, six workspaces)
assets/  icons/ themes/ ffmpeg_sources.json
scripts/ build_local.py build_release.py bootstrap.py diagnostics.py make_icons.py update_regression_baseline.py
packaging/ PyInstaller spec, launcher, Linux desktop-entry installer
tests/  pytest suite (+ regression baseline)
```

## Data flow

1. `audio_io.load_audio` reads the mix (read-only) → float32 stereo.
2. `analysis.analyze` measures the complete recording; `dynamics.find_passages` maps the song.
3. `engine.master` plans each stage from the analysis and settings and renders the chain:
   DC → subsonic → tonal EQ / reference EQ → tonal character → dynamic EQ → multiband → compression →
   LF stereo → enhancement → true-peak limiter. The deterministic pre-dynamics part is cached for reuse.
4. The master is analysed with the same code; passages are compared; metrics and stage records are
   produced.
5. `adaptive.master_adaptive` diagnoses problems and tries bounded revisions;
   `candidates` scores and recommends.
6. The user listens (A/B, loudness-matched). With three candidates, one is approved explicitly; a single
   master is exportable without an approval step (`session.export_label`).
7. `export.export_master` stages, verifies (`quality_control`) and publishes atomically, with backup
   and rollback.

The three candidates are rendered concurrently in threads when memory allows
(`jobs.parallel_workers` estimates about 130 bytes per sample frame per render and uses at most 60 % of
available RAM); NumPy/SciPy release the GIL during the heavy work. With little memory they render one
after another.

The GUI never runs DSP on the UI thread: `gui.workers.JobRunner` executes jobs on a `QThread` with
throttled progress signals and a `CancelToken`. Playback runs on miniaudio's native audio thread.
