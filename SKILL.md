---
name: podcast-audio
description: Edit and master interview podcast audio with bounded voice leveling, narration pause cleanup, intro/outro assembly, loudness and true-peak checks, and an optional quieter MP3. Use to prepare an episode's audio for publishing; dialogue cuts and listening review still need human editorial judgment.
---

# Podcast audio mastering

Level the voices before mastering. A show can hit its integrated LUFS target and
still have the host jumping between quiet and loud, because one average hides the
variation. Bounded voice leveling fixes that without crushing the dynamics.

## Inputs and defaults

The script expects an episode folder with exactly one interview `.wav` and one
`intro outro.mp3`. The MP3 holds the intro, a short gap, then the outro; the
script splits it at the longest internal silence and keeps 200 ms of that gap on
each cut edge. Keep media outside git.

Use the combined WAV when it already contains the approved interview edits. Use
the transcript to check timing and identify speaker turns. Separate recordings
can help when a mixed track cannot solve a problem, but their raw timelines may
differ. Preserve the original media and all dialogue unless cuts were requested.
In a combined track, simultaneous voices share the gain correction.

- Publishing default: **-16 LUFS integrated ±0.5**, measured on the final MP3.
- Optional quieter copy: **-18 LUFS** with the same leveling. An explicit
  loudness preference overrides the default via `--target-lufs`.
- Format: **48 kHz stereo MP3, 192 kbps CBR**. Tag it with `--title`, `--album`
  (the show) and `--artist` (the producer) when the user provides them.
- True peak: **below -1 dBTP** on the encoded MP3. The limiter works at -3 dB
  with 4× oversampling and compensated lookahead to keep encoding headroom.
- Structure: intro → 0.5 s gap → interview → 0.8 s gap → outro. Only the cut
  edges of the intro/outro get 150 ms fades; interview words are not crossfaded.
- Musical opening: the host's first word enters **after the first prominent
  musical hit and its initial decay**, so the impact is heard on its own. Cue
  against the actual track, not a fixed number of seconds, and lower the music
  bed before the voice enters. See [narration-pauses.md](references/narration-pauses.md).

Requires `ffmpeg`, `ffprobe`, and Python 3 with NumPy for voice leveling. If NumPy
is missing, use an environment that has it; do not silently skip the leveling.

## Workflow

1. Analyze first; this mode writes nothing:
   ```bash
   python3 -I <skill-dir>/scripts/master_episode.py "<episode folder>"
   ```
   Report source length, integrated loudness, loudness range, true peak and the
   proposed split. Intros often run 35–45 s; that is a clue, not a rule. Resolve
   a suspicious split from the media or from timing the user provides, then pass
   `--split SECONDS`. Never infer a safe cut from duration alone.
   Before assembling, review the narration's internal pauses and both joins. Long
   gaps are not intentional just because loudness passes. For cleanup, read
   [narration-pauses.md](references/narration-pauses.md). Keep every word and
   natural breaths; do not remove conversational pauses automatically.
2. Render the leveled master, optionally with the quieter copy:
   ```bash
   python3 -I <skill-dir>/scripts/master_episode.py "<episode folder>" --render --quieter \
     --album "Show name" --artist "Producer"
   ```
   Outputs go to `export/<episode> - balanced.mp3` and, with `--quieter`,
   `export/<episode> - balanced - quieter.mp3`, each with a JSON report of
   measurements and join times. Existing exports are refused; use a new
   `--output "/path/to/new-name.mp3"` for a revision. Both copies must pass
   verification before either is published.
3. Review variation as well as the average. The script checks the MP3's LUFS,
   true peak, duration, codec, rate, channels and bitrate, and measures the intro,
   the opening, middle and end of the interview, and the outro. Section deviations
   over 1 LU are warnings to investigate; short turns need not all match. Rounded
   transcript timestamps and overlapping speech limit per-speaker measurements.
   LRA is evidence, not a verdict: 3–5 LU suits most spoken shows but is not a
   requirement.
4. Supply a short before/after sample covering both voices and the opening join,
   and check the outro join. Listen for tone, pumping, noise changes, plosives and
   clicks when listening is available. Measurements do not establish those
   qualities, so say clearly which checks were measured and which were heard.
5. Deliver output paths, duration, loudness, true peak and join times. Keep
   approved exports intact when testing or revising.

## Processing and limits

`scripts/master_episode.py` stages the source loudness into the leveler's working
range, applies a 70 Hz high-pass, then calls `scripts/voice_leveling.py`. The
leveler follows speech energy in a three-second window, ignores quiet gaps,
limits gain to -6/+4 dB and smooths it over time. Stereo channels share one
envelope. Compression follows at 2.5:1 above -22 dBFS after +6 dB staging, with a
soft knee, 12 ms attack and 180 ms release. Each section is measured in its output
layout before normalization, then joined, limited, trimmed to target and encoded.
The final MP3 is measured again.

It does not separate simultaneous speakers or remove mouth noises. For material
that is already leveled, `--no-level-voices` skips the riding and compression but
keeps the high-pass and the mastering checks. Decide that from the source and the
user's request, not from integrated loudness alone.

Measure true peak on the native final stereo stream. For waveform diagnostics,
inspect channels separately or use an explicit unity-gain downmix: FFmpeg's
automatic stereo-to-mono conversion can raise correlated voice amplitude and
suggest clipping that is not there.
