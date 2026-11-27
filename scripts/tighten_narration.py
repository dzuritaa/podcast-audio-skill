#!/usr/bin/env python3
"""Propose narration silence cuts, or render a reviewed plan into a new WAV."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np

SR = 48000


def run(args):
    return subprocess.run(list(map(str, args)), capture_output=True, check=True)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8*1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def info(path):
    return json.loads(run(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
                          '-show_streams', '-show_format', '-of', 'json', path]).stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    analyze = commands.add_parser('analyze', help='Read-only analysis; JSON plan on stdout')
    analyze.add_argument('source', type=Path)
    analyze.add_argument('--start', type=float, default=0)
    analyze.add_argument('--duration', type=float, required=True)
    analyze.add_argument('--threshold-db', type=float, default=-42)
    analyze.add_argument('--min-pause', type=float, default=.4)
    analyze.add_argument('--keep', type=float, default=.28)
    render = commands.add_parser('render', help='Render reviewed JSON plan; refuse existing output')
    render.add_argument('plan', type=Path)
    render.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'analyze':
        numeric = [args.start, args.duration, args.threshold_db, args.min_pause, args.keep]
        if not all(math.isfinite(v) for v in numeric) or not (
                args.start >= 0 and args.duration > 0 and
                -90 < args.threshold_db < -20 and 0 < args.keep < args.min_pause):
            parser.error('Use finite times, start >= 0, duration > 0, 0 < keep < min-pause, and -90 < threshold < -20')
        source = args.source.resolve()
        if args.start+args.duration > float(info(source)['format']['duration'])+.02:
            parser.error('Selected interval exceeds source duration')
        log = run(['ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-ss', args.start,
                   '-i', source, '-t', args.duration, '-af',
                   f'silencedetect=n={args.threshold_db}dB:d={args.min_pause}',
                   '-f', 'null', '-']).stderr.decode()
        events = re.findall(r'silence_(start|end):\s*(-?[\d.]+)', log)
        spans, start = [], None
        for kind, value in events:
            if kind == 'start':
                start = float(value)
            elif start is not None:
                end = float(value)
                if start > .15 and end < args.duration-.15:
                    spans.append({'start': start+args.keep/2,
                                  'end': end-args.keep/2,
                                  'source_pause': [start, end], 'retained_seconds': args.keep})
                start = None
        print(json.dumps({'source': str(source), 'source_sha256': digest(source),
                          'selection_start': args.start, 'selection_duration': args.duration,
                          'sample_rate': SR, 'max_cut_peak_dbfs': min(-35, args.threshold_db+7),
                          'cuts': spans}, indent=2))
        return
    plan = json.loads(args.plan.read_text())
    source, output = Path(plan['source']).resolve(), args.output.resolve()
    report_path = output.with_suffix('.json')
    if output.suffix.lower() != '.wav':
        parser.error('--output must end in .wav')
    if output.exists() or report_path.exists():
        raise FileExistsError('Output or report already exists')
    if digest(source) != plan['source_sha256']:
        raise ValueError('Source hash changed since analysis')
    start, duration = float(plan['selection_start']), float(plan['selection_duration'])
    ceiling = float(plan.get('max_cut_peak_dbfs', -35))
    if not all(math.isfinite(v) for v in [start, duration, ceiling]) or not (
            start >= 0 and duration > 0 and -90 < ceiling <= -35):
        raise ValueError('Invalid selection or quiet-cut ceiling')
    channels = int(info(source)['streams'][0]['channels'])
    if channels not in (1, 2):
        raise ValueError('Only mono/stereo narration is supported')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.tighten-', dir=output.parent) as tmp_name:
        tmp = Path(tmp_name)
        raw = tmp/'source.f32'
        run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', start, '-i', source,
             '-t', duration, '-ar', SR, '-ac', channels, '-f', 'f32le', raw])
        samples = np.memmap(raw, dtype='<f4', mode='r').reshape(-1, channels)
        pieces, checks, cursor = [], [], 0
        edge = round(.005*SR)
        for row in plan['cuts']:
            begin, end = float(row['start']), float(row['end'])
            if not all(math.isfinite(v) for v in [begin, end]):
                raise ValueError('Non-finite cut time')
            first, last = round(begin*SR), round(end*SR)
            if not cursor <= first < last < len(samples) or first < edge or last+edge > len(samples):
                raise ValueError('Cuts must be ordered, non-overlapping and inside the selection')
            peak = float(np.max(np.abs(samples[first-edge:last+edge])))
            peak_db = float(20*np.log10(peak+1e-15))
            if peak_db > ceiling:
                raise ValueError(f'Cut or fade edge contains signal ({peak_db:.1f} dBFS): {begin}–{end}')
            piece = np.array(samples[cursor:first], copy=True)
            fade = min(edge, len(piece)//2)
            if fade:
                if cursor:
                    piece[:fade] *= np.linspace(0, 1, fade)[:, None]
                piece[-fade:] *= np.linspace(1, 0, fade)[:, None]
            pieces.append(piece)
            checks.append({'start': begin, 'end': end, 'removed_samples': last-first,
                           'cut_and_fade_peak_dbfs': peak_db})
            cursor = last
        tail = np.array(samples[cursor:], copy=True)
        if cursor:
            fade = min(edge, len(tail))
            tail[:fade] *= np.linspace(0, 1, fade)[:, None]
        pieces.append(tail)
        edited = np.concatenate(pieces)
        expected = len(samples)-sum(c['removed_samples'] for c in checks)
        if len(edited) != expected or not np.all(np.isfinite(edited)):
            raise RuntimeError('Invalid output samples')
        processed = tmp/'edited.f32'
        edited.astype('<f4').tofile(processed)
        wav = tmp/'edited.wav'
        run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'f32le', '-ar', SR,
             '-ac', channels, '-i', processed, '-c:a', 'pcm_s24le', wav])
        actual = info(wav)['streams'][0]
        if int(actual['duration_ts']) != expected or int(actual['channels']) != channels:
            raise RuntimeError('WAV sample count/channels changed')
        if digest(source) != plan['source_sha256']:
            raise RuntimeError('Source changed while rendering')
        report = {'source': str(source), 'source_sha256': plan['source_sha256'],
                  'selection_start': start, 'input_samples': len(samples),
                  'output_samples': expected, 'sample_rate': SR, 'channels': channels,
                  'removed_seconds': (len(samples)-expected)/SR, 'cuts': checks,
                  'gain_changed': False, 'source_unchanged': True,
                  'listening_review_performed': False}
        report_file = tmp/'report.json'
        report_file.write_text(json.dumps(report, indent=2)+'\n')
        os.link(wav, output)
        try:
            os.link(report_file, report_path)
        except OSError:
            output.unlink()
            raise
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
