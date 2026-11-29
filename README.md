# podcast-audio

An agent skill for mastering interview podcasts. It levels the voices, cleans up
pauses in the narration, assembles intro and outro around the interview, and
checks loudness and true peak on the final MP3. It also exports an optional
quieter copy.

It works with Claude Code, Codex and any host that reads the
[Agent Skills](https://agentskills.io) format. The instructions are in
[SKILL.md](SKILL.md).

## Why it exists

I edit an interview podcast. I used to master each episode by hand, and an
episode could pass its loudness target while the host's voice still jumped
between quiet and loud. I turned that process into this skill with Claude and
Codex, and refined it on real episodes: the bounded voice leveling, the rule that
the narration waits for the first musical hit, and the pause cleanup all came out
of listening reviews.

The skill is careful about what it can and cannot know. It analyzes before
writing anything, never overwrites an export, writes a JSON report for every
file, and keeps measured checks separate from listening. Numbers do not tell you
whether a splice clicks.

## What's inside

| File | Purpose |
|---|---|
| `SKILL.md` | The skill: defaults, workflow and limits. |
| `references/narration-pauses.md` | Opening pace, voice entry after the musical hit, and pause cleanup. |
| `scripts/master_episode.py` | Analyzes (writes nothing) or renders the episode master. Refuses to overwrite exports. |
| `scripts/voice_leveling.py` | Bounded gain riding (-6/+4 dB) with one envelope for both channels. |
| `scripts/tighten_narration.py` | Proposes silence cuts in the narration and renders a reviewed plan to a new WAV. |
| `scripts/test_voice_leveling.py` | Regression tests for the leveler. |

## Requirements

- `ffmpeg` and `ffprobe` on the PATH
- Python 3 with NumPy

## Install

```sh
git clone https://github.com/dzuritaa/podcast-audio-skill.git
ln -s "$PWD/podcast-audio-skill" ~/.claude/skills/podcast-audio   # Claude Code
ln -s "$PWD/podcast-audio-skill" ~/.agents/skills/podcast-audio   # Codex
```

Start a new session so the host picks it up.

## Use

Ask for it by name (`/podcast-audio master the episode in ./ep42`) or describe the
task. You can also run the scripts directly:

```sh
python3 -I scripts/master_episode.py "./ep42"                       # analyze only
python3 -I scripts/master_episode.py "./ep42" --render --quieter \
  --album "Show name" --artist "Producer"
python3 -I scripts/test_voice_leveling.py                           # tests
```

The episode folder needs one interview `.wav` and one `intro outro.mp3`. The
`.gitignore` excludes audio formats, so media never ends up in git.

## License

MIT. See [LICENSE](LICENSE).

## GameTalks profile

The separate `gametalks-audio` skill calls this engine with album and artist tag
defaults. Explicit CLI tags override those defaults. Keep mastering and DSP fixes
here, then run the shared leveler tests and the GameTalks profile tests. Both skills
link to their canonical checkouts; do not maintain copied engines per provider.
