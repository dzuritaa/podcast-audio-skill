# Narration pauses and opening pace

Apply this to the intro/outro narration before mixing music. Preserve words,
expressive pauses and breaths. Silence detection proposes edits; it does not
prove that speech can be cut. Do not apply blanket silence removal to the
interview or to an existing music mix. Keep the approved voice master and earlier
exports intact, and put revisions in a new output directory.

## Voice entry after the opening musical hit

Let the first prominent hit of the opening music play on its own. The first
spoken syllable comes after the hit's main body and initial decay, with a brief
natural handoff. The music can continue as a quieter bed under the narration, but
the voice must not mask or overlap the opening impact. Duck the bed before the
first syllable, not after speech has started.

Find this cue in the actual music using its energy envelope and waveform, and
by listening when possible. Look for the first prominent accent, not the track's
loudest peak. A fixed five- or ten-second delay will not reliably land after it.
Keep the opening short without cutting the hit to bring the voice in earlier, and
review the exported sample from the hit through the first spoken sentence.

## Find and shorten dead space

1. Establish the real intro/outro boundary from the wording as well as the
   waveform. The longest silence can sit inside the introduction itself.
2. Inspect pauses in the isolated narration: between a name and a role, between
   sentences, and in the handoff after the last introductory phrase. A useful
   starting point is silence below -42 dBFS lasting at least 0.4 s; check the
   source level and room noise before adopting that threshold.
3. Shorten long gaps from their quiet center. Keeping about 0.22–0.32 s usually
   sounds natural; let meaning and breath decide each cut. Keep consonants and
   word tails. Do not merge silences across a quiet syllable or breath between
   them. Rounded ASR word times alone are unsafe cut points.
4. Use short fades (about 5 ms) only on quiet splice edges to avoid clicks. Never
   time-stretch speech to close gaps. Re-measure the edited narration before gain
   matching and music ducking, and rebuild timings from sample counts.
5. Check the full opening through the first question. Leading silence in the
   interview adds to the musical transition, so trim leading non-speech only after
   checking the waveform and the first word. A short musical opening and a direct
   handoff beat dead air. Keep the interview's spoken content and its approved
   gain and compression.

## Helper

`scripts/tighten_narration.py` analyzes only the selected narration interval and
prints a proposed JSON plan without changing any audio:

```bash
python3 -I <skill-dir>/scripts/tighten_narration.py analyze \
  "/path/intro outro.mp3" --start 0 --duration 51.175 > /tmp/intro-plan.json
```

Review the source times and proposed cuts, and delete any intentional pause from
the plan. `--threshold-db`, `--min-pause` and `--keep` adjust the defaults. Then
render the reviewed plan into a new WAV:

```bash
python3 -I <skill-dir>/scripts/tighten_narration.py render \
  /tmp/intro-plan.json --output "/path/new-revision/intro-tightened.wav"
```

The helper checks the source hash, refuses existing outputs, keeps the native
channel count at 48 kHz, checks that cut regions and fade edges stay quiet, and
writes a matching JSON report. It only changes timing; gain matching, limiting
and music assembly stay separate. It leaves leading and trailing silence out of
automatic proposals, so handle those edges explicitly in the montage.
`master_episode.py` does not run this helper; feed it the edited narration.

Deliver an opening sample with the narration and the first question, plus the
revised full episode. Verify every phrase is still there, the splice edges are
quiet, and the interview keeps its approved signal. Local ASR can check content;
neither measurements nor ASR replace listening for pace or artifacts.
