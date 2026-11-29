#!/usr/bin/env python3
"""Analyze or master a podcast interview with bounded voice leveling.

Default is read-only analysis. --render writes a new balanced MP3; --quieter adds
an export 2 LU quieter. Originals and existing exports are never overwritten.
Requires ffmpeg/ffprobe; rendering with gain riding also requires NumPy.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TARGET_LUFS = -16.0
MAX_TRUE_PEAK = -1.0
LIMIT_DB = -3.0
TOLERANCE_LU = 0.5
SAMPLE_RATE = 48000
GAP_AFTER_INTRO = 0.5
GAP_BEFORE_OUTRO = 0.8
VOICE_CHAIN = ('volume=6dB,'
               'acompressor=threshold=-22dB:ratio=2.5:attack=12:release=180:knee=2.828:makeup=1')
LIMITER = (f'aresample=192000,alimiter=limit={10 ** (LIMIT_DB / 20):.8f}:'
           'attack=5:release=100:level=false:latency=true,aresample=48000')
FLOAT_STEREO = ['-ar', str(SAMPLE_RATE), '-ac', '2', '-c:a', 'pcm_f32le']


def run(command):
    result = subprocess.run(list(map(str, command)), capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr[-3000:])
    return result


def ffmpeg(*args):
    return run(['ffmpeg', '-hide_banner', '-nostats', '-y', *args]).stderr


def probe(path):
    return json.loads(run(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
                          '-show_streams', '-show_format', '-of', 'json', path]).stdout)


def duration(path):
    return float(probe(path)['format']['duration'])


def loudness(path, start=None, length=None):
    seek = [] if start is None else ['-ss', str(start)]
    trim = [] if length is None else ['-t', str(length)]
    log = ffmpeg(*seek, '-i', str(path), *trim, '-af', 'ebur128=peak=true', '-f', 'null', '-')
    summary = log[log.rfind('Summary:'):]
    values = {}
    for name, pattern in [('lufs', r'I:\s+(-?[\d.]+|-inf) LUFS'),
                          ('lra', r'LRA:\s+([\d.]+) LU'),
                          ('true_peak_dbtp', r'Peak:\s+(-?[\d.]+|-inf) dBFS')]:
        match = re.search(pattern, summary)
        if not match:
            raise RuntimeError(f'Could not measure {name} in {path}')
        values[name] = float(match[1])
    if not all(math.isfinite(v) for v in values.values()) or values['lufs'] <= -69:
        raise ValueError(f'No measurable programme audio in {path}')
    return values


def find_split(path):
    log = ffmpeg('-i', str(path), '-af', 'silencedetect=n=-45dB:d=0.8', '-f', 'null', '-')
    starts = map(float, re.findall(r'silence_start: (-?[\d.]+)', log))
    ends = map(float, re.findall(r'silence_end: ([\d.]+)', log))
    total = duration(path)
    inner = [(s, e) for s, e in zip(starts, ends) if s > 5 and e < total - 5]
    if not inner:
        raise ValueError('No internal intro/outro silence found; use --split SECONDS.')
    start, end = max(inner, key=lambda pair: pair[1] - pair[0])
    return start + 0.2, end - 0.2


def find_files(episode):
    wavs = [p for p in episode.glob('*.wav') if 'intro' not in p.name.lower()]
    intros = [p for p in episode.glob('*.mp3') if 'intro' in p.name.lower()]
    if len(wavs) != 1 or len(intros) != 1:
        raise ValueError(f'Expected one interview WAV and one intro/outro MP3 in {episode}')
    return wavs[0], intros[0]


def section_checks(path, interview_start, interview_length, outro_start, intro_length, outro_length):
    sections = [('intro', 0, intro_length), ('outro', outro_start, outro_length)]
    window = min(300, interview_length)
    for name, offset in [('opening', 0), ('middle', (interview_length-window)/2),
                         ('end', interview_length-window)]:
        sections.append(('interview_' + name, interview_start + offset, window))
    return {name: loudness(path, start, length) for name, start, length in sections}


def tags(args, interview):
    """ID3 tags for the export; album and artist are only written when given."""
    values = [('title', args.title or interview.stem), ('album', args.album), ('artist', args.artist)]
    return [item for key, value in values if value for item in ('-metadata', f'{key}={value}')]


def render(args, interview, io, intro_end, outro_start, source_stats):
    output = (args.output or args.episode_dir / 'export' / (interview.stem + ' - balanced.mp3')).resolve()
    if output.suffix.lower() != '.mp3':
        raise ValueError('--output must end in .mp3')
    targets = [(output, args.target_lufs)]
    if args.quieter:
        targets.append((output.with_stem(output.stem + ' - quieter'), args.target_lufs - 2))
    for path, _ in targets:
        for candidate in (path, path.with_suffix('.json')):
            if candidate.exists():
                raise FileExistsError(f'Will not overwrite {candidate}; choose another --output.')
    channels = int(probe(interview)['streams'][0]['channels'])
    if channels not in (1, 2):
        raise ValueError('The voice leveler accepts mono or stereo interviews.')
    leveling = None
    if not args.no_level_voices:
        # File-based import also works with python -I, which excludes the script dir.
        spec = importlib.util.spec_from_file_location('voice_leveling', Path(__file__).with_name('voice_leveling.py'))
        leveling = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(leveling)
        except ModuleNotFoundError as error:
            raise RuntimeError('Voice leveling requires NumPy in this Python environment.') from error
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.podcast-audio-', dir=output.parent) as work:
        tmp = Path(work)
        ride_stats = None
        voice = tmp / 'voice.wav'
        if leveling:
            raw, ridden = tmp / 'source.f32', tmp / 'ridden.f32'
            # Stage different recording levels near the reviewed recipe's operating
            # range. Native channels stay intact; stereo loudness includes both.
            reference = -27.0 + (3.0103 if channels == 2 else 0)
            gain = reference - source_stats['lufs']
            ffmpeg('-i', str(interview), '-af', f'volume={gain:.6f}dB,highpass=f=70',
                   '-ar', str(SAMPLE_RATE), '-ac', str(channels), '-f', 'f32le', str(raw))
            ride_stats = leveling.ride_file(raw, ridden, channels)
            ffmpeg('-f', 'f32le', '-ar', str(SAMPLE_RATE), '-ac', str(channels), '-i', str(ridden),
                   '-af', VOICE_CHAIN, *FLOAT_STEREO, str(voice))
        else:
            ffmpeg('-i', str(interview), '-af', 'highpass=f=70', *FLOAT_STEREO, str(voice))
        voice_stats = loudness(voice)
        print(f'Processed voices: {voice_stats}; gain ride: {ride_stats}', flush=True)
        intro, outro = tmp / 'intro.wav', tmp / 'outro.wav'
        ffmpeg('-i', str(io), '-t', str(intro_end), '-af',
               f'afade=t=out:st={max(intro_end-0.15, 0)}:d=0.15', *FLOAT_STEREO, str(intro))
        ffmpeg('-ss', str(outro_start), '-i', str(io), '-af', 'afade=t=in:d=0.15', *FLOAT_STEREO, str(outro))
        parts = []
        for source in (intro, voice, outro):
            gain = args.target_lufs - loudness(source)['lufs']
            leveled = tmp / ('lvl_' + source.name)
            ffmpeg('-i', str(source), '-af', f'volume={gain:.6f}dB', *FLOAT_STEREO, str(leveled))
            parts.append(leveled)
        joined = tmp / 'joined.wav'
        graph = (f'[0:a]apad=pad_dur={GAP_AFTER_INTRO}[a];'
                 f'[1:a]apad=pad_dur={GAP_BEFORE_OUTRO}[b];'
                 f'[a][b][2:a]concat=n=3:v=0:a=1,{LIMITER}[out]')
        ffmpeg('-i', str(parts[0]), '-i', str(parts[1]), '-i', str(parts[2]),
               '-filter_complex', graph, '-map', '[out]', *FLOAT_STEREO, str(joined))
        premaster = loudness(joined)
        interview_start = intro_end + GAP_AFTER_INTRO
        interview_length = duration(interview)
        outro_timeline = interview_start + interview_length + GAP_BEFORE_OUTRO
        expected = outro_timeline + duration(outro)
        prepared = []
        for index, (path, target) in enumerate(targets):
            encoded = tmp / f'export-{index}.mp3'
            gain = target - premaster['lufs']
            ffmpeg('-i', str(joined), '-af', f'volume={gain:.6f}dB,{LIMITER}',
                   '-ar', str(SAMPLE_RATE), '-ac', '2', '-c:a', 'libmp3lame', '-b:a', '192k',
                   *tags(args, interview), str(encoded))
            stats = loudness(encoded)
            info = probe(encoded)
            stream = info['streams'][0]
            actual_duration = float(info['format']['duration'])
            checks = {
                'loudness': abs(stats['lufs'] - target) <= TOLERANCE_LU,
                'peak': stats['true_peak_dbtp'] < MAX_TRUE_PEAK,
                'format': (stream['codec_name'] == 'mp3' and int(stream['sample_rate']) == SAMPLE_RATE
                           and int(stream['channels']) == 2 and int(stream['bit_rate']) == 192000),
                'duration': abs(actual_duration - expected) < 0.1,
            }
            sections = section_checks(encoded, interview_start, interview_length, outro_timeline,
                                      intro_end, duration(outro))
            warnings = [f'{name} is {data["lufs"]:.1f} LUFS (target {target})'
                        for name, data in sections.items() if abs(data['lufs'] - target) > 1]
            report = {'output': str(path), 'target_lufs': target, **stats,
                      'duration': actual_duration, 'checks': checks, 'sections': sections,
                      'warnings': warnings, 'source_interview': source_stats,
                      'processed_interview': voice_stats, 'gain_ride': ride_stats,
                      'interview_start': interview_start, 'outro_start': outro_timeline,
                      'listening_review_performed': False}
            print(json.dumps(report, indent=2), flush=True)
            if not all(checks.values()):
                raise RuntimeError(f'Export failed verification: {checks}; no new exports published.')
            report_path = tmp / f'export-{index}.json'
            report_path.write_text(json.dumps(report, indent=2) + '\n')
            prepared.extend([(encoded, path), (report_path, path.with_suffix('.json'))])
        # Create hard links only after both outputs pass; an existing name cannot
        # be overwritten, even if it appeared while rendering. Roll back on failure.
        published = []
        try:
            for source, destination in prepared:
                os.link(source, destination)
                published.append(destination)
        except OSError:
            for path in reversed(published):
                path.unlink()
            raise
        for path, _ in targets:
            print(f'Exported: {path}', flush=True)


def main(*, default_album=None, default_artist=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('episode_dir', type=Path)
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--split', type=float, help='Explicit intro/outro cut in seconds')
    parser.add_argument('--target-lufs', type=float, default=TARGET_LUFS)
    parser.add_argument('--quieter', action='store_true', help='Also export 2 LU quieter')
    parser.add_argument('--output', type=Path, help='New MP3 path; existing files are refused')
    parser.add_argument('--title', help='MP3 title tag; defaults to the interview file name')
    parser.add_argument('--album', default=default_album, help='MP3 album tag, usually the show name')
    parser.add_argument('--artist', default=default_artist, help='MP3 artist tag, usually the producer')
    parser.add_argument('--no-level-voices', action='store_true', help='Skip riding/compression for already leveled voices')
    args = parser.parse_args()
    if not math.isfinite(args.target_lufs) or not -69 < args.target_lufs < 0:
        parser.error('--target-lufs must be finite, between -69 and 0')
    args.episode_dir = args.episode_dir.resolve()
    interview, io = find_files(args.episode_dir)
    io_length = duration(io)
    intro_end, outro_start = find_split(io) if args.split is None else (args.split, args.split)
    if not (math.isfinite(intro_end) and 0.15 < intro_end <= outro_start < io_length-0.15):
        parser.error('--split must leave audio on both sides of the cut')
    source, intro_stats = loudness(interview), loudness(io)
    print(f'Episode: {interview.stem}\nInterview: {duration(interview):.3f}s {source}\n'
          f'Intro/outro: {io_length:.3f}s {intro_stats}\n'
          f'Split: intro 0-{intro_end:.3f}s, outro {outro_start:.3f}-{io_length:.3f}s', flush=True)
    if not args.render:
        print('Analysis only; no files written. Use --render to export.')
        return
    render(args, interview, io, intro_end, outro_start, source)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError) as error:
        sys.exit(str(error))
