# Measurements, decision thresholds and technical scores

All measurements are made over the **complete recording**. Nothing is decided from the first seconds
or a short excerpt. Values below are the defaults in the source (`analysis.THRESHOLDS`,
`dynamics.LIMITS`, `engine`, `candidates.WEIGHTS`).

## Loudness and peaks

| Measurement | Method |
| --- | --- |
| Integrated loudness (LUFS) | ITU-R BS.1770-4: K-weighting, 400 ms blocks, 75 % overlap, absolute gate -70 LUFS, relative gate -10 LU. Cross-checked against `pyloudnorm` in the tests (±0.1 LU). |
| Momentary / short-term loudness | 400 ms / 3 s windows every 100 ms |
| Loudness range (LRA) | EBU Tech 3342: short-term values, -70 LUFS absolute and -20 LU relative gate, 95th − 10th percentile |
| Sample peak | maximum absolute sample value |
| True peak (dBTP) | 4× polyphase oversampling, per channel, processed in chunks |
| RMS | plain RMS of both channels (dBFS, not sine-referenced) |
| Crest factor | sample peak − RMS |
| Peak-to-loudness ratio (PLR) | true peak − integrated loudness |
| Dynamic-range estimate | 3 s blocks: second-highest peak vs RMS of the loudest 20 % of blocks |

## Stereo

Correlation of L/R, side/mid energy ratio, low-frequency (<120 Hz, zero-phase low-pass) correlation and
side/mid ratio, mono fold-down level change.

## Spectrum

Welch PSD (~170 ms Hann segments) averaged over both channels, normalised to its own total energy, so
tonal comparisons are independent of level. Broad regions: Sub 20–60 Hz, Bass 60–250 Hz, Low-mid
250–500 Hz, Mid 500 Hz–2 kHz, Upper-mid 2–4 kHz, Presence 4–6 kHz, Brilliance 6–20 kHz, plus
1/3-octave bands 25 Hz–16 kHz.

**Tonal model** (corridor centre, not a target to copy): flat 40–160 Hz, falling 3.2 dB/octave above
160 Hz, natural roll-offs below 40 Hz and above 12 kHz. It is aligned to the mix by a best-fit offset
over 200 Hz–5 kHz.

## Decision thresholds

| Stage | Engages when | Bounded by |
| --- | --- | --- |
| DC offset correction | \|DC\| > -50 dBFS | mean removal |
| Subsonic filter | energy below 25 Hz > -24 dB of total | 22 Hz high-pass, 12 dB/oct (24 dB/oct when > -18 dB) |
| Tonal EQ | a region deviates > 2.5 dB from the tonal model | half of the excess beyond 1 dB, max ±1.5 dB per region, broad minimum-phase curve |
| Reference EQ | a reference is loaded and influence > 0 | region differences clipped to ±3 dB, scaled by influence, overall level change removed |
| Tonal character | slider not at centre | high shelf 7 kHz ±1.5 dB, low shelf 120 Hz ±0.5 dB; exact bypass at centre |
| Dynamic EQ | a 1/3-octave band (200 Hz–10 kHz) rises > 6 dB above its median level relative to the mix and > 4 dB above neighbouring bands, for 0.5–25 % of the time (3-frame averaged) | 2.5:1 above a threshold 6 dB over the band's median, max 3 dB cut, up to three bands |
| Multiband dynamics | low (<120 Hz) or high (>5 kHz) band level relative to the mix varies > 6 dB (95th − 50th percentile) | ratio 1.5–2.5:1, max 1.5–3 dB, mid band never processed |
| Broadband compression | limiting alone would need > 60 % of the permitted reduction, or PLR > 14 dB with > 3 dB of gain required; never when crest factor < 8 dB | ratio 1.3–2.5:1, threshold placed relative to loud passages (90th percentile detector level) so quiet passages stay below it; attack 20–35 ms preserves transients; max 2–6 dB |
| LF stereo stabilisation | LF correlation < 0.5 or LF side/mid > -9 dB | side below 100 Hz reduced 50 % (80 % if correlation < 0) |
| Harmonic enhancement | only when enabled by the user | 2× oversampled parallel saturation above 150 Hz, drive ≤ 2.5, blend ≤ 35 % |
| True-peak limiter | always (sets the final level) | stereo-linked, 4× oversampled detection, 1.5 ms lookahead, program-dependent release. The input gain is chosen to reach the target unless that needs more than the permitted reduction (99.5th percentile of 10 ms frames); then the target is deliberately missed |

Ceiling safety: the limiter aims 0.1 dB below the ceiling and verifies the true peak of its output,
adding up to three residual passes if needed.

## Whole-song dynamics

Passages are found from changes in 1 s short-term loudness and spectral centroid (minimum 4 s, maximum
32 s). Descriptors are relative to the song and only descriptive:

* **Quiet**: > 4 LU below the duration-weighted average; **Loud**: > 1.5 LU above, or the loudest passage
* **Dense**: crest factor > 1 dB below the median with no more transients than usual
* **Dynamic**: loudness spread > 7 LU or crest factor > 3 dB above the median
* **Transient-heavy**: transient density > 1.5 × median (and ≥ 2/s) with strong onsets (> 8 dB)
* **Sustained**: few transients and modest spread; **Highly compressed**: crest factor < 8 dB

Per passage, before/after changes in RMS, crest factor, loudness, onset strength at the original's
transient positions, spectral centroid, compressor and limiter gain reduction are measured. Flags:
crest loss > 3 dB, transient loss > 3 dB, mean limiter or compressor reduction > 4 dB, and a song-level
warning when the loudness contrast between passages shrinks by more than 3 LU.

## Technical score (0–100)

| Component | Weight | Formula (clipped to 0–100) |
| --- | --- | --- |
| Loudness | 0.18 | 100 − 25 × \|LUFS − requested target\| |
| Transients | 0.16 | 100 + 15 × min(0, mean transient change) + 8 × min(0, worst passage change + 1) |
| Dynamics | 0.12 | 100 + 8 × min(0, crest change + 1) |
| Loudness range | 0.08 | 100 + 12 × min(0, LRA change + 0.5) |
| Limiter | 0.12 | 100 − 12 × max(0, GR99.5 − 1) − 3 × max(0, peak GR − 3) |
| Compression | 0.08 | 100 − 15 × max(0, mean active GR − 0.5) |
| Tonal | 0.12 | 100 − 20 × max(0, unintended tonal change − 0.5) |
| Stereo | 0.08 | 100 − 200 × correlation loss − 200 × LF correlation loss (beyond 0.02) |
| Reference | 0.06 | 100 − 25 × mean region distance to the reference (only with a reference) |

Hard requirements (a candidate is ineligible if any fails): true peak ≤ ceiling + 0.05 dB, sample peak
below 0 dBFS, finite samples, internal verification passed.

The score is a transparent summary of the measurements above. **It is not a measure of perceived audio
quality and does not prove that a master sounds professionally mastered.**

## Adaptive revisions

After each render the engine checks, in order: true peak above ceiling, localised transient loss
(< -3 dB) with compression active, heavy limiting with dynamic loss, mean compression > 3 dB, localised
transient loss without compression, increased distance to the reference, unintended tonal change > 2 dB
caused by dynamics processing, tonal deviation > 2.5 dB from tonal EQ, low-band change > 1.5 dB, poor LF
stereo compatibility. The first unresolved problem changes one parameter (e.g. compression × 0.6, target
−1 LU, reference influence × 0.5, tonal correction × 0.5, permitted limiting × 0.75). A revision is
accepted only when the score improves by ≥ 0.5 and all hard requirements pass. At most three attempts are
made; each is recorded with before/after measurements and the reason it was accepted or rejected.

## Export rendering

WAV 16/24-bit are quantised by the application with TPDF dither (±1 LSB) and written as integers; 32-bit
float is written unchanged. The source sample rate is kept unless a conversion is chosen; converted audio
(polyphase resampling) receives a true-peak safety pass that only reduces peaks above the ceiling, and the
report states this. MP3 (≤ 48 kHz by format) and M4A are encoded by FFmpeg from a 32-bit float
intermediate of the approved master, never from another lossy file.

## Export verification

Each exported file is re-opened (MP3/M4A decoded with FFmpeg) and checked for: decode success, channel
count, sample rate, duration change (≤ 0.5 ms lossless, ≤ 60 ms lossy; ≤ 250 ms lossy = warning), finite
samples, silence, loudness vs the approved master (±0.1 LU lossless, ±0.5 LU lossy), true peak vs the
ceiling (overshoot is a failure for WAV and a reported warning for MP3/M4A), aligned
signal-to-difference ratio vs the master (≥ 60 dB lossless, ≥ 12 dB lossy) and broad spectral
difference below 6 kHz (≤ 1.5 dB).
